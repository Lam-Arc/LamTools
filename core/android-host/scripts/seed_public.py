"""Seed the generated Tauri/Wry inputs from their checked Cargo versions before attestation."""
import os
import re
from pathlib import Path
import tomllib

def source(name: str, version: str) -> Path:
    if not any(p['name']==name and p['version']==version for p in packages):
        raise RuntimeError('Unexpected Android SDK dependency: '+name)
    candidates = sorted((cargo/'registry/src').glob(f'*/{name}-{version}'))
    if not candidates:
        raise FileNotFoundError('Run cargo fetch --locked first: ' + name)
    return candidates[0]

def put(target: Path, data: str) -> None:
    if target.exists() and target.read_text('utf8') != data:
        raise RuntimeError('Refusing to replace generated input: ' + str(target))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(data, encoding='utf8', newline='\n')

host = Path(__file__).resolve().parents[1] / 'src-tauri'
cargo = Path(os.environ.get('CARGO_HOME', Path.home()/'.cargo'))
packages = tomllib.loads((host/'Cargo.lock').read_text('utf8'))['package']
app = 'com.lamtools.sunday.core'
gradle = host/'gen/android/app'
if not (gradle/'build.gradle.kts').is_file():
    raise RuntimeError('Run tauri android init first')
node = gradle/'src/main/java'/app.replace('.', '/')/'generated'
tauri = source('tauri','2.12.5')/'mobile'
put(node/'TauriActivity.kt', (tauri/'android-codegen/TauriActivity.kt').read_text('utf8').replace('{{package}}',app))
put(gradle/'proguard-tauri.pro', (tauri/'proguard-tauri.pro').read_text('utf8').replace('$PACKAGE',app))
for file in (source('wry','0.57.1')/'src/android/kotlin').iterdir():
    if not file.is_file() or file.suffix not in ('.kt','.pro'):
        continue
    heading = '# THIS FILE IS AUTO-GENERATED. DO NOT MODIFY!!\n\n' if file.suffix=='.pro' else '/* THIS FILE IS AUTO-GENERATED. DO NOT MODIFY!! */\n\n'
    text = file.read_text('utf8').replace('{{package}}',app).replace('{{package-unescaped}}',app)
    text = text.replace('{{library}}','sunday_android_host_lib').replace('{{class-extension}}','').replace('{{class-init}}','')
    put(node/file.name, heading+text)
