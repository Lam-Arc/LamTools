"""user:“有任何需要下载的资源你都可以直接下到e盘”+(外部内核按需下载、固定版本、校验来源和哈希；不会随应用强制分发)。"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
from pathlib import Path
import zipfile

import httpx

ENGINES = {
    'aria2': {'binary': 'aria2c', 'repo': 'aria2/aria2', 'version': 'release-1.37.0', 'asset': 'aria2-1.37.0-win-64bit-build1.zip', 'sha256': '67d015301eef0b612191212d564c5bb0a14b5b9c4796b76454276a4d28d9b288', 'license': 'GPL-2.0-or-later', 'checksum_source': 'https://github.com/microsoft/winget-pkgs/blob/master/manifests/a/aria2/aria2/1.37.0/aria2.aria2.installer.yaml'},
    'mihomo': {'binary': 'mihomo', 'repo': 'MetaCubeX/mihomo', 'version': 'v1.19.33', 'asset': 'mihomo-windows-amd64-compatible-v1.19.33.zip', 'sha256': '7aaf636a4f2172dcd8ec34ac4f52797b059195e5afd6409508c963e545f8864d', 'license': 'GPL-3.0', 'checksum_source': 'https://api.github.com/repos/MetaCubeX/mihomo/releases/tags/v1.19.33'},
}


# Official MetaCubeX release ID 492203737; API-published sizes/SHA256 checked
# 2026-12-22. The upstream rolling tag is never trusted without these hashes.
GEO_ASSETS = {
    "Country.mmdb": ("country.mmdb", 919306441, 7651972, "5f1f154a7e42033876932006ecec6439569d021de000c7e00a6d32a7b7514cd9"),
    "geoip.dat": ("geoip.dat", 919306511, 16694876, "ccffaf79d3d76e0474ebdf5c9abc33cd6912f68a22898abddf32c8c063f0eeef"),
    "GeoSite.dat": ("geosite.dat", 919306652, 4378050, "6734dce0c57972222548ed53ecb2b7bbec0d65041a55ac57e743afe8798031a0"),
    "geoip.metadb": ("geoip.metadb", 919306557, 8537284, "ad4dfb7dea31c94bb637721f43cf0e9adba27cb6ea0910327d16d53d228ce7eb"),
}
GEO_ORIGIN = "https://github.com/MetaCubeX/meta-rules-dat"
GEO_API = "https://api.github.com/repos/MetaCubeX/meta-rules-dat"

def _geo_valid(path, spec):
    return path.is_file() and path.stat().st_size == spec[2] and hashlib.sha256(path.read_bytes()).hexdigest() == spec[3]

def _ensure_runtime_geo(root, data_dir, preserve_existing=False):
    """Never contact the network on cold runtime bootstrap."""
    import shutil
    source = root / 'resources' / 'geo'
    if not (source / 'LICENSE.txt').is_file() or not (source / 'NOTICE.txt').is_file():
        raise ValueError('Mihomo GEO 数据许可和来源缺失，请重新构建应用')
    for name, spec in GEO_ASSETS.items():
        if not _geo_valid(source / name, spec):
            raise ValueError('随包 GEO 数据缺失或校验失败，请重新构建应用: ' + name)
    destination = data_dir / 'runtime'
    destination.mkdir(parents=True, exist_ok=True)
    for name, spec in GEO_ASSETS.items():
        target = destination / name
        if preserve_existing and target.is_file() and target.stat().st_size > 0:
            continue  # a running old engine may own an older dataset
        if _geo_valid(target, spec):
            continue
        temp = destination / (name + '.sunday-next')
        try:
            shutil.copyfile(source / name, temp)
            if not _geo_valid(temp, spec):
                raise ValueError('GEO 数据写入校验失败: ' + name)
            os.replace(temp, target)
        finally:
            temp.unlink(missing_ok=True)

async def prepare_geo_bundle(source):
    source.mkdir(parents=True, exist_ok=True)
    async def fetch(client, name, spec):
        destination = source / name
        if _geo_valid(destination, spec):
            return
        urls = [
            f"{GEO_API}/releases/assets/{spec[1]}",
            f"{GEO_ORIGIN}/releases/download/latest/{spec[0]}",
        ]
        for url in urls:
            temp = source / (name + '.next')
            try:
                async with client.stream('GET', url, headers={'Accept': 'application/octet-stream'}) as reply:
                    reply.raise_for_status()
                    count = 0
                    with temp.open('wb') as out:
                        async for chunk in reply.aiter_bytes():
                            count += len(chunk)
                            if count > spec[2]:
                                raise ValueError('GEO 数据超过锁定大小')
                            out.write(chunk)
                if _geo_valid(temp, spec):
                    os.replace(temp, destination)
                    return
            except (httpx.HTTPError, ValueError):
                continue
            finally:
                temp.unlink(missing_ok=True)
        raise ValueError('官方 GEO 数据下载或固定 SHA 校验失败: ' + name)
    async with httpx.AsyncClient(follow_redirects=True, timeout=60, trust_env=True,
                                 headers={'User-Agent': 'Sunday-Network-Release'}) as client:
        await asyncio.gather(*(fetch(client, n, x) for n, x in GEO_ASSETS.items()))
        if not (source / 'LICENSE.txt').is_file():
            response = await client.get(f"{GEO_API}/license")
            response.raise_for_status()
            import base64
            doc = response.json()
            if doc.get('license', {}).get('spdx_id') != 'GPL-3.0':
                raise ValueError('GEO 上游许可不匹配')
            (source / 'LICENSE.txt').write_bytes(base64.b64decode(doc['content']))
    notice = [
        'Mihomo GEO bootstrap data; distributed under upstream GPL-3.0.',
        'Official source, build scripts and attribution: ' + GEO_ORIGIN,
        'Official release ID 492203737: ' + GEO_ORIGIN + '/releases/tag/latest',
        'Sources used by upstream: https://github.com/Loyalsoldier/geoip',
        'https://github.com/Loyalsoldier/v2ray-rules-dat',
        'https://github.com/v2fly/domain-list-community',
        'https://github.com/blackmatrix7/ios_rule_script',
        'Each vendored file is pinned to the following release asset ID and SHA256:',
    ] + [f'{name} asset={spec[1]} bytes={spec[2]} sha256={spec[3]}' for name, spec in GEO_ASSETS.items()]
    (source / 'NOTICE.txt').write_text('\n'.join(notice)+'\n', encoding='utf-8')


async def install_engine(data_dir: Path, params: dict):
    key = params.get('engine')
    if key not in ENGINES:
        raise ValueError('请选择 aria2 或 mihomo')
    spec = ENGINES[key]
    binary = spec['binary']
    destination = data_dir / 'engines'
    destination.mkdir(parents=True, exist_ok=True)
    source = params.get('path')
    url = f"https://github.com/{spec['repo']}/releases/download/{spec['version']}/{spec['asset']}"
    if source:
        # Local import accepts the original pinned archive, not an unverified executable.
        path = Path(source)
        if not path.is_absolute() or path.stat().st_size > 60 * 1024 * 1024:
            raise ValueError('请选择小于 60 MB 的官方 ZIP 绝对路径')
        archive = await asyncio.to_thread(path.read_bytes)
    else:
        async with httpx.AsyncClient(follow_redirects=True, timeout=30, trust_env=False) as client:
            async with client.stream('GET', url) as response:
                response.raise_for_status()
                chunks = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(chunks) + len(chunk) > 60 * 1024 * 1024:
                        raise ValueError('内核下载超过大小限制')
                    chunks.extend(chunk)
                archive = bytes(chunks)
    if hashlib.sha256(archive).hexdigest() != spec['sha256']:
        raise ValueError('官方内核 ZIP 校验失败，未安装或执行')
    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        candidates = [entry for entry in bundle.infolist() if Path(entry.filename).name.lower().endswith('.exe')]
        if len(candidates) != 1 or candidates[0].file_size > 80 * 1024 * 1024:
            raise ValueError('内核压缩包结构不符合预期')
        executable = bundle.read(candidates[0])
    if not executable.startswith(b'MZ'):
        raise ValueError('内核不是有效的 Windows 程序')
    temporary = destination / f'{binary}.next'
    await asyncio.to_thread(temporary.write_bytes, executable)
    os.replace(temporary, destination / f'{binary}.exe')
    receipt = {**spec, 'source': url, 'binary_sha256': hashlib.sha256(executable).hexdigest()}
    await asyncio.to_thread((destination / f'{binary}.receipt.json').write_text, json.dumps(receipt, indent=2), encoding='utf-8')
    return {'installed': key, 'version': spec['version'], 'license': spec['license']}


async def ensure_bundled_engine(root: Path, data_dir: Path, key: str, *, preserve_existing_geo: bool = False):
    # user:“建议还是集成一下吧，尽量不把这些安装操作留给用户”+(从随插件提供的已验证文件自动准备运行副本)。
    import shutil
    spec = ENGINES[key]
    binary = spec['binary']
    source = root / 'resources' / 'engines'
    receipt_path = source / f'{binary}.receipt.json'
    receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
    if receipt.get('sha256') != spec['sha256'] or receipt.get('version') != spec['version']:
        raise ValueError('随插件提供的内核版本不匹配，请重新构建插件')
    expected = receipt['binary_sha256']
    if key == 'mihomo':
        await asyncio.to_thread(_ensure_runtime_geo, root, data_dir, preserve_existing_geo)
    destination = data_dir / 'engines'
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / f'{binary}.exe'
    if target.is_file() and await asyncio.to_thread(lambda: hashlib.sha256(target.read_bytes()).hexdigest()) == expected:
        await asyncio.to_thread(shutil.copyfile, receipt_path, destination / receipt_path.name)
        return
    bundled = source / f'{binary}.exe'
    if await asyncio.to_thread(lambda: hashlib.sha256(bundled.read_bytes()).hexdigest()) != expected:
        raise ValueError('随插件提供的内核校验失败')
    temporary = destination / f'{binary}.next'
    await asyncio.to_thread(shutil.copyfile, bundled, temporary)
    os.replace(temporary, target)
    await asyncio.to_thread(shutil.copyfile, receipt_path, destination / receipt_path.name)


async def prepare_bundle():
    data_dir = Path(__file__).resolve().parent / 'resources'
    for key in ENGINES:
        spec = ENGINES[key]
        existing = data_dir / 'engines' / f"{spec['binary']}.receipt.json"
        if existing.is_file():
            receipt = json.loads(existing.read_text(encoding='utf-8'))
            executable = data_dir / 'engines' / f"{spec['binary']}.exe"
            if executable.is_file() and receipt.get('sha256') == spec['sha256'] and hashlib.sha256(executable.read_bytes()).hexdigest() == receipt.get('binary_sha256') and (data_dir / 'engines' / f'{key}.LICENSE.txt').is_file():
                print(f'Verified bundled {key}')
                continue
        await install_engine(data_dir, {'engine': key})
        spec = ENGINES[key]
        async with httpx.AsyncClient(follow_redirects=True, timeout=30, trust_env=False) as client:
            response = await client.get(f"https://api.github.com/repos/{spec['repo']}/contents/COPYING?ref={spec['version']}" if key == 'aria2' else f"https://api.github.com/repos/{spec['repo']}/contents/LICENSE?ref={spec['version']}", headers={'User-Agent': 'Sunday-Network-Build'})
            response.raise_for_status()
            import base64
            license_text = base64.b64decode(response.json()['content'])
        (data_dir / 'engines' / f'{key}.LICENSE.txt').write_bytes(license_text)
        print(f"Prepared {key} {spec['version']} ({spec['license']})")

    await prepare_geo_bundle(data_dir / 'geo')


if __name__ == '__main__':
    asyncio.run(prepare_bundle())
