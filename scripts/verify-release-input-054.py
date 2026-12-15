"""Download the two fixed Windows 0.3.54 release inputs for isolated installer QA.
This workflow reads the release and its exact files. It cannot replace the
pinned runtime with the generic CI build or publish the draft.
"""
import hashlib,json,os,subprocess,sys
from pathlib import Path
BASE='repos/Lam-Arc/LamTools/releases'
EXPECTED={'Sunday_0.3.54_x64-setup.exe':(885786516,190036465,'470d9d81f5e05e8c292fb60b9d46f690973698553692c797d8d42493f0c0363f'),
          'desktop-update.json':(885786159,1642,'d5dbfcac3afe19f170d5fbfad6df1a069de5cd23c51a75fba2b929a2f6e22094')}
def require(ok,why):
    if not ok:
        raise RuntimeError(why)
def main():
    require(os.environ.get('GITHUB_REPOSITORY')=='Lam-Arc/LamTools' and os.environ.get('GITHUB_REF')=='refs/tags/v0.3.54','Unexpected repository or release')
    root=Path(os.environ['RUNNER_TEMP'])/'installer-054'
    root.mkdir()
    draft=json.loads(subprocess.check_output(['gh','api','--method','GET',BASE+'/483453840']))
    require(draft['id']==483453840 and draft['tag_name']=='v0.3.54' and not draft['prerelease'],'Release identity mismatch')
    for name,(ident,size,digest) in EXPECTED.items():
        rows=[r for r in draft['assets'] if r['name']==name]
        require(len(rows)==1,'Missing or duplicate asset: '+name)
        row=rows[0]
        require(row['id']==ident and row['state']=='uploaded' and row['size']==size and row['digest']=='sha256:'+digest,'Staged metadata mismatch: '+name)
        target=root/name
        with target.open('xb') as output:
            subprocess.run(['gh','api','--method','GET',BASE+'/assets/'+str(ident),'-H','Accept: application/octet-stream'],stdout=output,check=True,timeout=540)
        with target.open('rb') as stream:
            actual=hashlib.file_digest(stream,'sha256').hexdigest()
        require(target.stat().st_size==size and actual==digest,'Transferred bytes mismatch: '+name)
        print('Verified',name,size,actual,flush=True)
    m=json.loads((root/'desktop-update.json').read_bytes())
    n='Sunday_0.3.54_x64-setup.exe'
    require(m['version']=='0.3.54' and m['size']==EXPECTED[n][1] and m['sha256']==EXPECTED[n][2],'Manifest mismatch')
    require(m['download_url']=='https://github.com/Lam-Arc/LamTools/releases/download/v0.3.54/'+n,'Unexpected installer URL')
if __name__=='__main__':
    main()
