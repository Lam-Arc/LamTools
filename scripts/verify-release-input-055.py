import hashlib,json,os,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent
REPO='Lam-Arc/LamTools'
VER='0.3.55'
PRIOR='Sunday_0.3.54_x64-setup.exe'
PRIOR_SHA='470d9d81f5e05e8c292fb60b9d46f690973698553692c797d8d42493f0c0363f'
PRIOR_SIZE=190036465
BASE='repos/'+REPO+'/releases'
def check(cond,reason):
    if not cond: raise RuntimeError(reason)
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def gh(*args):
    return json.loads(subprocess.check_output(['gh','api',*args],timeout=120))
def download(row,out,expected):
    name,size,digest=expected
    check(row['name']==name and row['state']=='uploaded' and row['size']==size and row['digest']=='sha256:'+digest,'Metadata mismatch '+name)
    with out.open('xb') as f:
        subprocess.run(['gh','api','--method','GET',BASE+'/assets/'+str(row['id']),'-H','Accept: application/octet-stream'],stdout=f,check=True,timeout=540)
    check(out.stat().st_size==size and sha(out)==digest,'Transferred bytes mismatch '+name)
    print('Verified',name,size,digest,flush=True)
def main():
    check(os.environ.get('GITHUB_REPOSITORY')==REPO and os.environ.get('GITHUB_REF')=='refs/tags/v'+VER,'Repository or tag mismatch')
    root=Path(os.environ['RUNNER_TEMP'])/'installer-055';root.mkdir()
    expected=json.loads((ROOT/'release-input-055.json').read_bytes())
    releases=gh(BASE+'?per_page=20')
    draft=[r for r in releases if r['tag_name']=='v'+VER]
    check(len(draft)==1 and draft[0]['draft'] and not draft[0]['prerelease'],'Unique approved draft required')
    rows={r['name']:r for r in draft[0]['assets']}
    check(set(rows)==set(expected),'Draft asset set mismatch')
    for name,x in expected.items():
        check(rows[name]['state']=='uploaded' and rows[name]['size']==x['size'] and rows[name]['digest']=='sha256:'+x['sha256'],'Draft source or setup pin mismatch: '+name)
        if name.endswith(('.exe','.json')):download(rows[name],root/name,(name,x['size'],x['sha256']))
    n='Sunday_0.3.55_x64-setup.exe'
    m=json.loads((root/'desktop-update.json').read_bytes())
    check((m['version'],m['size'],m['sha256'])==(VER,expected[n]['size'],expected[n]['sha256']),'Manifest mismatches staged installer')
    check(m['download_url']==f'https://github.com/{REPO}/releases/download/v{VER}/{n}','Wrong update URL')
    prior=gh(BASE+'/tags/v0.3.54')
    row=[r for r in prior['assets'] if r['name']==PRIOR]
    check(len(row)==1,'Previous public installer not unique')
    download(row[0],root/PRIOR,(PRIOR,PRIOR_SIZE,PRIOR_SHA))
if __name__=='__main__':main()
