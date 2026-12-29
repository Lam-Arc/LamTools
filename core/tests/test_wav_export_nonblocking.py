import asyncio
import json
import threading
import time
import wave

import pytest

from lamtools_core.local_models import wav_jobs


@pytest.mark.parametrize('slow_stage', ['progress', 'pcm', 'flush'])
def test_wav_export_slow_storage_does_not_block_other_requests(tmp_path, monkeypatch, slow_stage):
    started = threading.Event()
    finished = threading.Event()
    original_save = wav_jobs.atomic_write_text
    original_write = wave.Wave_write.writeframesraw
    original_fsync = wav_jobs.os.fsync
    # Capture the end-of-file flush only; history durability has its own case.
    def slow():
        started.set()
        time.sleep(.25)
        finished.set()

    def save(path, value):
        if slow_stage == 'progress' and json.loads(value).get('completedClauses') == 1 and json.loads(value)['status'] == 'running':
            slow()
        return original_save(path, value)

    def write(output, data):
        if slow_stage == 'pcm':
            slow()
        return original_write(output, data)

    def fsync(fd):
        if slow_stage == 'flush':
            slow()
        return original_fsync(fd)

    monkeypatch.setattr(wav_jobs, 'atomic_write_text', save)
    monkeypatch.setattr(wave.Wave_write, 'writeframesraw', write)
    if slow_stage == 'flush':
        monkeypatch.setattr(wav_jobs.os, 'fsync', fsync)

    async def exercise():
        async def desktop(body):
            kind = body['request']['kind']
            if kind == 'export_start':
                return {'busy': False, 'total': 1}
            if kind == 'next':
                return {'busy': False, 'sampleRate': 24000, 'pcm': 'AQACAA==', 'finished': True}
            assert kind == 'stop'
            return {'busy': False}

        history = None if slow_stage == 'flush' else tmp_path / 'history'
        jobs = wav_jobs.WavJobs(desktop, history=history)
        path = tmp_path / 'result.wav'
        job = jobs.submit(wav_jobs.WavRequest(text='test', voice='test', path=str(path)))
        task = jobs.tasks[job['id']]
        try:
            deadline = asyncio.get_running_loop().time() + 2
            while not started.is_set() and asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(.005)
            assert started.is_set()
            assert not finished.is_set(), 'slow WAV storage blocked the Core event loop'
            assert jobs.get(job['id'])['status'] == 'running'
            await asyncio.wait_for(task, 3)
            assert jobs.get(job['id'])['status'] == 'complete'
            with wave.open(str(path), 'rb') as output:
                assert output.readframes(2) == b'\x01\x00\x02\x00'
        finally:
            await jobs.close()

    asyncio.run(exercise())


def test_wav_cancel_waits_for_inflight_write_before_cleanup(tmp_path, monkeypatch):
    entered = threading.Event()
    release = threading.Event()
    completed = threading.Event()
    original = wave.Wave_write.writeframesraw

    def write(output, pcm):
        entered.set()
        if not release.wait(2):
            raise AssertionError('Core was blocked during write')
        original(output, pcm)
        completed.set()

    monkeypatch.setattr(wave.Wave_write, 'writeframesraw', write)

    async def exercise():
        stopped = []
        async def desktop(body):
            req = body['request']
            if req['kind'] == 'export_start':
                return {'busy': False, 'total': 1}
            if req['kind'] == 'next':
                return {'busy': False, 'sampleRate': 24000, 'pcm': 'AQACAA==', 'finished': True}
            assert req['kind'] == 'stop'
            stopped.append(req['id'])
            return {'busy': False}

        history = tmp_path / 'history'
        jobs = wav_jobs.WavJobs(desktop, history=history)
        path = tmp_path / 'cancel.wav'
        job = jobs.submit(wav_jobs.WavRequest(text='test', voice='test', path=str(path)))
        try:
            assert await asyncio.to_thread(entered.wait, 2)
            cancellation = asyncio.create_task(jobs.cancel(job['id']))
            await asyncio.sleep(.02)
            assert not cancellation.done()
            assert not completed.is_set()
            assert list(tmp_path.glob('*.partial'))
            release.set()
            result = await asyncio.wait_for(cancellation, 3)
            assert completed.is_set()
            assert result['status'] == 'cancelled'
            assert not path.exists()
            assert not list(tmp_path.glob('*.partial'))
            assert stopped == [job['id']]
            assert json.loads((history / (job['id'] + '.json')).read_text())['status'] == 'cancelled'
        finally:
            release.set()
            await jobs.close()

    asyncio.run(exercise())


def test_wav_terminal_receipt_waits_for_history_and_cancel_cannot_undo_publish(tmp_path, monkeypatch):
    entered = threading.Event()
    release = threading.Event()
    original = wav_jobs.atomic_write_text

    def save(path, value):
        if json.loads(value)['status'] == 'complete':
            entered.set()
            if not release.wait(2):
                raise AssertionError('Core blocked during receipt persistence')
        original(path, value)

    monkeypatch.setattr(wav_jobs, 'atomic_write_text', save)

    async def exercise():
        async def desktop(body):
            kind = body['request']['kind']
            if kind == 'export_start':
                return {'busy': False, 'total': 1}
            if kind == 'next':
                return {'busy': False, 'sampleRate': 24000, 'pcm': 'AQACAA==', 'finished': True}
            assert kind == 'stop'
            return {'busy': False}

        history = tmp_path / 'history'
        jobs = wav_jobs.WavJobs(desktop, history=history)
        path = tmp_path / 'complete.wav'
        job = jobs.submit(wav_jobs.WavRequest(text='test', voice='test', path=str(path)))
        try:
            assert await asyncio.to_thread(entered.wait, 2)
            assert path.exists()
            assert jobs.get(job['id'])['status'] == 'running'
            cancel = asyncio.create_task(jobs.cancel(job['id']))
            await asyncio.sleep(.02)
            assert not cancel.done()
            release.set()
            result = await asyncio.wait_for(cancel, 3)
            assert result['status'] == 'complete'
            assert json.loads((history / (job['id'] + '.json')).read_text())['status'] == 'complete'
            with wave.open(str(path), 'rb') as output:
                assert output.readframes(2) == b'\x01\x00\x02\x00'
        finally:
            release.set()
            await jobs.close()

    asyncio.run(exercise())
