import hashlib,json,os,pathlib,re,subprocess,sys
R='Lam-Arc/LamTools'; B='203db07d77ec78d26bcb40916901754eed07a32e'; RUN=53283307516; TAG='v0.4.17'; setup='Sunday_0.4.17_x64-setup.exe'
D=pathlib.Path(os.environ['RUNNER_TEMP'])/'installer-0417'; D.mkdir(exist_ok=True)
COMPANIONS={'Sunday-TTS-Shared-CUDA-12.8-v1-windows-x64.zip','Sunday-0.3.54-CrossDesk-dependencies.zip','Sunday-0.3.54-CrossDesk-source.zip','Sunday-0.3.54-Slint-crates.zip'}
notes='修复界面布局、渐隐与 Markdown 表格渲染、暗浅色用户气泡、菜单与控件；优化截屏问答的 Markdown、连续追问与窗口交接；修复任务结束后引导状态不同步、队列与会话可靠性问题。'
def run(*args):subprocess.run(list(args),check=True,timeout=1800)
def api(p,payload=None):
 args=['gh','api','repos/'+R+'/'+p];data=None
 if payload is not None:args+=['--method','POST','--input','-'];data=json.dumps(payload,ensure_ascii=True).encode()
 return json.loads(subprocess.check_output(args,input=data,timeout=180))
def pin(f):
 with f.open('rb') as s:return {'size':f.stat().st_size,'sha256':hashlib.file_digest(s,'sha256').hexdigest()}
def pins(d):return {a['name']:{'size':a['size'],'sha256':a['digest'].removeprefix('sha256:')} for a in d['assets'] if a['state']=='uploaded' and (a.get('digest') or '').startswith('sha256:')}
def asset(d,name,expected):
 r=[a for a in d['assets'] if a['name']==name];assert len(r)==1 and pins(d)[name]==expected,name
 path=D/name
 if path.exists():assert pin(path)==expected,name;return path
 with path.open('xb') as f:subprocess.run(['gh','api',f'repos/{R}/releases/assets/{r[0]["id"]}','-H','Accept: application/octet-stream'],stdout=f,check=True,timeout=900)
 assert pin(path)==expected,name;return path
assert os.environ['GITHUB_REPOSITORY']==R and os.environ['GITHUB_REF']=='refs/heads/sunday/windows-release-0.4.17-QA'
build=api(f'actions/runs/{RUN}');assert build['head_sha']==B and build['status']=='completed' and build['conclusion']=='success',build
jobs=api(f'actions/runs/{RUN}/jobs')['jobs'];j=[j for j in jobs if j['name']=='build-windows'];assert len(j)==1 and j[0]['conclusion']=='success'
required={'Verify and recover pinned standalone assets (0.4.17)','Bundle backend with PyInstaller','Stage app payload and build Sunday installer','Smoke Sunday installer lifecycle and data preservation','Upload installer as build artifact (manual run)'}
assert required <= {x['name'] for x in j[0]['steps'] if x['conclusion']=='success'}
run('gh','run','download',str(RUN),'--repo',R,'--name','sunday-installer','--dir',str(D))
run('gh','run','download',str(RUN),'--repo',R,'--name','desktop-update-manifest','--dir',str(D))
p=pin(D/setup);m=json.loads((D/'update-manifest.json').read_bytes());assert (m['version'],m['size'],m['sha256'])==('0.4.17',p['size'],p['sha256'])
m['download_url']=f'https://github.com/{R}/releases/download/{TAG}/{setup}';m['release_url']=f'https://github.com/{R}/releases/tag/{TAG}';m['release_notes']=notes
(D/'desktop-update.json').write_text(json.dumps(m,ensure_ascii=False,indent=2)+'\n','utf8')
prior=api('releases/tags/v0.4.16');assert not prior['draft'] and not prior['prerelease'] and prior['target_commitish']=='d707a69e970ffee21e8f50f8490fcb5b858455e6'
known=json.loads(pathlib.Path('scripts/release-input-0416.json').read_bytes());assert COMPANIONS < known.keys()
assert pins(prior)['Sunday_0.4.16_x64-setup.exe']==known['Sunday_0.4.16_x64-setup.exe']
expected={setup:p,'desktop-update.json':pin(D/'desktop-update.json'),**{n:known[n] for n in COMPANIONS}}
# No accidental replacement or unrelated release target.
assert api('git/ref/heads/sunday/windows-release-0.4.17')['object']['sha']==B
drafts=[x for x in api('releases?per_page=100') if x['tag_name']==TAG];assert len(drafts)<=1
draft=drafts[0] if drafts else api('releases',dict(tag_name=TAG,target_commitish=B,name='Sunday Windows 0.4.17',body=notes,draft=True,prerelease=False))
assert draft['draft'] and not draft['prerelease'] and draft['target_commitish']==B
assert all(expected.get(n)==v for n,v in pins(draft).items()) and len(draft['assets'])==len(pins(draft))
for name in sorted(expected):
 if name in pins(draft):continue
 if name in COMPANIONS:asset(prior,name,known[name])
 run('gh','release','upload',TAG,str(D/name),'--repo',R)
draft=api('releases/'+str(draft['id']));assert draft['draft'] and draft['target_commitish']==B and pins(draft)==expected
# Retrieve the actual draft bytes, not just original local artifacts.
for name in (setup,'desktop-update.json'):
 path=D/name;path.unlink();asset(draft,name,expected[name])
asset(prior,'Sunday_0.4.16_x64-setup.exe',known['Sunday_0.4.16_x64-setup.exe'])
(D/'draft-proof.json').write_text(json.dumps(dict(id=draft['id'],source=B,run=RUN,pins=expected),indent=2),'utf8')
print('Draft staged and verified, not published.',draft['id'])
