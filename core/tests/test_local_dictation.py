"""user:“本地轻量语音识别功能”+(从桌面专有入口验收到结果；不采集麦克风)。"""
import asyncio
import base64
from hashlib import sha256
import io
import os
from pathlib import Path
import tarfile
import wave
import zipfile

import httpx
import pytest
from fastapi import FastAPI

from lamtools_core.local_models import dictation_assets as assets
from lamtools_core.local_models.dictation import Dictation
from lamtools_voice.dictation_worker import clean, join_segments
from lamtools_core.local_models.router import DesktopModels, create_router

RUN = 'a' * 32
CHUNK = base64.b64encode(b'\x01\x07' * 2560).decode()


async def test_main_window_token_and_local_only(tmp_path):
    models = DesktopModels(tmp_path)
    models.enabled = True  # Exercise the Windows bridge on all CI platforms.
    app = FastAPI()
    app.include_router(create_router(models, 'local-secret'))
    for host, token, status in [('127.0.0.1', '', 403), ('192.0.2.1', 'local-secret', 403),
                                ('127.0.0.1', 'local-secret', 200)]:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=(host, 11)),
                                     base_url='http://127.0.0.1') as client:
            result = await client.post('/local-models', headers={'X-Sunday-Models': token},
                                       json={'action': 'dictation', 'request': {'kind': 'status'}})
            assert result.status_code == status
            if status == 200:
                assert result.json()['ready'] == []
    assert not any(tmp_path.rglob('*'))  # 状态检查不能生成录音、缓存或下载文件
    await models.close()


def test_text_preserves_mixed_words_and_drops_unknown():
    assert clean(' 请打开 Sunday 的设置， 切换到本地模型 ') == '请打开 Sunday 的设置，切换到本地模型'
    assert clean('unk> <unk> <unk>') == ''
    assert join_segments('今天是星期二', '请整理笔记') == '今天是星期二，请整理笔记'
    assert join_segments('第一句。', '第二句') == '第一句。第二句'
    assert join_segments('How are you?', 'See you.') == 'How are you? See you.'


@pytest.mark.parametrize('extension', ['.whl', '.tar.bz2'])
def test_extract_only_pinned_members_and_refuse_tampering(tmp_path, extension):
    archive = tmp_path / ('mock' + extension)
    allowed = 'model/tokens.txt'
    if extension == '.whl':
        with zipfile.ZipFile(archive, 'w') as z:
            z.writestr(allowed, b'tokens')
            z.writestr('../outside', b'ignored')
    else:
        with tarfile.open(archive, 'w:bz2') as t:
            for name in (allowed, '../outside'):
                entry = tarfile.TarInfo(name)
                entry.size = 6
                t.addfile(entry, io.BytesIO(b'tokens'))
    member = assets.Member(allowed, 6, sha256(b'tokens').hexdigest())
    spec = assets.Archive('https://github.com/mock' + extension, archive.stat().st_size,
                          sha256(archive.read_bytes()).hexdigest(), (member,))
    folder = tmp_path / 'voice'
    assets.unpack(archive, folder, spec)
    assert [p.name for p in folder.iterdir()] == ['tokens.txt']
    assert not (tmp_path / 'outside').exists()
    assert assets.valid(folder, spec)
    (folder / 'tokens.txt').write_bytes(b'change')
    assert not assets.valid(folder, spec)
    archive.write_bytes(b'!' * spec.size)
    with pytest.raises(ValueError):
        assets.unpack(archive, folder, spec)
    assert (folder / 'tokens.txt').read_bytes() == b'change'


async def test_only_explicit_install_can_use_network(tmp_path, monkeypatch):
    voice = Dictation(tmp_path)
    called = asyncio.Event()

    async def install(*_, transfer=None):
        assert callable(transfer)
        called.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(assets, 'install', install)
    monkeypatch.setattr('lamtools_core.local_models.dictation.supported', lambda: True)
    state = await voice.action({'kind': 'status'})
    assert state['ready'] == []
    assert 41_000_000 < state['downloads']['zh'] < 44_000_000
    assert 154_000_000 < state['downloads']['mixed'] < 156_000_000
    for request in ({'kind': 'install', 'pack': '../mix'}, {'kind': 'install', 'pack': 'zh', 'url': 'http://example.com'},
                    {'kind': 'begin', 'pack': 'zh', 'id': RUN}, {'kind': 'feed', 'id': RUN}):
        with pytest.raises(ValueError):
            await voice.action(request)
    assert not called.is_set()
    assert (await voice.action({'kind': 'install', 'pack': 'zh'}))['busy']
    await asyncio.wait_for(called.wait(), 1)
    assert not (await voice.action({'kind': 'cancel_install'}))['busy']
    await voice.close()


async def test_frames_are_bounded_ordered_and_session_scoped(tmp_path, monkeypatch):
    voice = Dictation(tmp_path)
    calls = []

    def exchange(pack, packet):
        calls.append((pack, packet))
        return '打开编辑器'

    monkeypatch.setattr(voice, '_exchange', exchange)
    monkeypatch.setattr(assets, 'ready', lambda *_, **kwargs: True)
    await voice.action({'kind': 'begin', 'pack': 'zh', 'id': RUN})
    feed = dict(kind='feed', id=RUN, seq=0, pcm=CHUNK, rate=16000)
    for bad in (dict(id='b'*32), dict(seq=1), dict(pcm='not-pcm'), dict(rate=999999),
                dict(pcm=base64.b64encode(b'x' * 3).decode()), dict(pcm=CHUNK * 28)):
        with pytest.raises(ValueError):
            await voice.action({**feed, **bad})
    assert len(calls) == 1
    result = await voice.action(feed)
    assert result['text'] == '打开编辑器'
    await voice.action({'kind': 'abort', 'id': 'b'*32})
    with pytest.raises(ValueError):
        await voice.action(feed)
    assert (await voice.action({'kind': 'finish', 'id': RUN, 'seq': 1}))['text'] == '打开编辑器'
    with pytest.raises(ValueError):
        await voice.action({**feed, 'seq': 1})
    await voice.close()


@pytest.mark.skipif(not os.getenv('SUNDAY_SPEECH_FIXTURES'), reason='requires local release archives and test WAVs')
@pytest.mark.parametrize('pack', ['zh', 'mixed'])
async def test_offline_audio_through_real_worker(tmp_path, pack, monkeypatch):
    fixtures = Path(os.environ['SUNDAY_SPEECH_FIXTURES'])
    for archive, root in assets.components(tmp_path, pack):
        await asyncio.to_thread(assets.unpack, fixtures / archive.url.rsplit('/', 1)[1], root, archive)
    voice = Dictation(tmp_path)
    baseline = sorted(tmp_path.rglob('*'))
    try:
        for sample in (['test_00.wav', 'test_07.wav'] if pack == 'mixed' else ['test_00.wav', 'test_03.wav']):
            assert pack in (await voice.action({'kind': 'status'}))['ready']
            await voice.action(dict(kind='begin', pack=pack, id=RUN))
            with wave.open(str(fixtures / sample)) as stream:
                partial, seq = False, 0
                while chunk := stream.readframes(2560):
                    result = await voice.action(dict(kind='feed', id=RUN, seq=seq, rate=16000,
                                                     pcm=base64.b64encode(chunk).decode()))
                    partial |= bool(result['text'])
                    seq += 1
            assert partial
            text = (await voice.action(dict(kind='finish', id=RUN, seq=seq)))['text']
            expected = {'test_00.wav': '会议记录', 'test_03.wav': '天气', 'test_07.wav': 'Python'}
            assert expected[sample] in text
        assert sorted(tmp_path.rglob('*')) == baseline
    finally:
        await voice.close()


def test_worker_imports_neither_core_nor_network_stack(tmp_path):
    import subprocess
    import sys

    result = subprocess.run(
        [sys.executable, '-I', '-S', '-c',
         'import sys; sys.path.insert(0,sys.argv[1]); from lamtools_voice import dictation_worker; '
         'assert not (set(sys.modules) & {"lamtools_core","httpx","numpy","onnxruntime","uvicorn"})',
         str(Path(__file__).resolve().parents[1] / 'src')],
        cwd=tmp_path, timeout=8, capture_output=True,
    )
    assert result.returncode == 0, result.stderr


async def test_download_refuses_redirect_outside_the_pins(tmp_path, monkeypatch):
    calls = []

    def network(request):
        calls.append(request.url.host)
        return httpx.Response(302, headers={'Location': 'http://127.0.0.1/asset'})

    monkeypatch.setattr(assets, 'httpx_client_kwargs',
                        lambda url: dict(transport=httpx.MockTransport(network), trust_env=False))
    with pytest.raises(ValueError, match='integrity'):
        await assets._fetch(assets.PACKS['zh'], tmp_path / 'part', lambda _: None)
    assert calls == ['github.com']
    assert not list(tmp_path.iterdir())


async def test_download_resumes_only_matching_ranges(tmp_path, monkeypatch):
    requests = []

    def network(request):
        requests.append(request.headers.get('range'))
        if len(requests) == 1:
            # Simulate a prematurely closed response, not a manifest for a 2-byte object.
            return httpx.Response(200, headers={'Content-Length': '5'}, content=b'ab')
        return httpx.Response(206, headers={'Content-Range': 'bytes 2-4/5'}, content=b'cde')

    monkeypatch.setattr(assets, 'httpx_client_kwargs',
                        lambda url: dict(transport=httpx.MockTransport(network), trust_env=False))
    archive = assets.Archive('https://github.com/tar', 5, sha256(b'abcde').hexdigest(), ())
    target = tmp_path / 'file'
    await assets._fetch(archive, target, lambda _: None)
    assert requests == [None, 'bytes=2-']
    assert target.read_bytes() == b'abcde'


def test_verification_cancelled_before_publish(tmp_path):
    import threading

    source = tmp_path / 'test.whl'
    with zipfile.ZipFile(source, 'w') as z:
        z.writestr('model/ok', b'abcd')
    member = assets.Member('model/ok', 4, sha256(b'abcd').hexdigest())
    pinned = assets.Archive('https://github.com/test.whl', source.stat().st_size,
                            sha256(source.read_bytes()).hexdigest(), (member,))
    signal = threading.Event()
    signal.set()
    with pytest.raises(asyncio.CancelledError):
        assets.unpack(source, tmp_path / 'ready', pinned, signal)
    assert not (tmp_path / 'ready' / 'ok').exists()


async def test_install_rejects_redirected_speech_folder_before_download(tmp_path, monkeypatch):
    target = tmp_path / 'dictation'
    started = False

    async def fetch(*_):
        nonlocal started
        started = True
        raise AssertionError('should not download into a redirected directory')

    monkeypatch.setattr(Path, 'is_junction', lambda p: p == target)
    monkeypatch.setattr(assets, '_fetch', fetch)
    with pytest.raises(ValueError, match='integrity'):
        await assets.install(target, 'zh', lambda *_: None)
    assert not started and not target.exists()


def test_already_installed_runtime_is_not_replaced_while_in_use(tmp_path, monkeypatch):
    archive = tmp_path / 'runtime.whl'
    with zipfile.ZipFile(archive, 'w') as z:
        z.writestr('lib/voice.dll', b'abcd')
    member = assets.Member('lib/voice.dll', 4, sha256(b'abcd').hexdigest())
    spec = assets.Archive('https://github.com/runtime.whl', archive.stat().st_size,
                          sha256(archive.read_bytes()).hexdigest(), (member,))
    folder = tmp_path / 'voice'
    assets.unpack(archive, folder, spec)

    def locked(*_):
        raise PermissionError('another process uses this DLL')

    monkeypatch.setattr(Path, 'replace', locked)
    assets.unpack(archive, folder, spec)
    assert assets.valid(folder, spec)


def test_only_cold_start_uses_longer_deadline(tmp_path):
    from types import SimpleNamespace
    from lamtools_voice import dictation_worker as worker

    voice = Dictation(tmp_path)
    waits = []
    voice.loaded = ('mixed', False, False)
    voice.process = SimpleNamespace(is_alive=lambda: True)
    voice.pipe = SimpleNamespace(send_bytes=lambda _: None, poll=lambda t: not waits.append(t),
                                 recv_bytes=lambda _: b'+')
    voice._transact('mixed', worker.BEGIN)
    voice._transact('mixed', worker.END)
    assert 15 < waits[0] < 35
    assert waits[1] < 15
