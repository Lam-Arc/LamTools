"""Deterministic authored material studies for Sunday UI Lab.
No external imagery: signed-distance geometry, ray normals, analytic lighting
and layered procedural micrograin. Output is an authored background asset,
not a filter over the interface.
"""
from pathlib import Path
import numpy as np
from PIL import Image
ROOT=Path(__file__).parent/"art-assets"
W,H=900,1350
Y,X=np.mgrid[0:H,0:W].astype(np.float32)
u=X/(W-1); v=Y/(H-1)
rng=np.random.default_rng(1229)
grain=rng.normal(0,.8,(H,W)).astype(np.float32)
def normalize(a):
    return a/np.maximum(np.linalg.norm(a,axis=-1,keepdims=True),1e-6)
def rgb(r,g,b):return np.array([r,g,b],np.float32)
def gauss(a,b,sx,sy):return np.exp(-((u-a)/sx)**2-((v-b)/sy)**2)
def save(name,arr):
    arr=np.clip(arr+grain[...,None],0,255).astype(np.uint8)
    Image.fromarray(arr).save(ROOT/name,quality=94,subsampling=0,optimize=True)
def rot(ax,ay,az):
    cx,sx=np.cos(ax),np.sin(ax);cy,sy=np.cos(ay),np.sin(ay);cz,sz=np.cos(az),np.sin(az)
    return np.array([[cz,-sz,0],[sz,cz,0],[0,0,1]],np.float32)@np.array([[cy,0,sy],[0,1,0],[-sy,0,cy]],np.float32)@np.array([[1,0,0],[0,cx,-sx],[0,sx,cx]],np.float32)

def nocturne():
    # One cut, tilted obsidian torus, lit by a wide blue studio softbox and
    # neutral edge strip. Orthographic camera behaves like a physical product shot.
    background=rgb(13,15,20)+gauss(.36,.56,.65,.72)[...,None]*rgb(5,8,15)+gauss(.9,.94,.48,.34)[...,None]*rgb(9,13,24)
    xx=(u-.73)*3.0
    yy=(.82-v)*4.5
    r=rot(.82,-.32,-.38)
    # render only lower region, keep the message area quiet.
    mask=(v>.39)&(u>.04)
    px=xx[mask];py=yy[mask]
    t=np.zeros_like(px)
    def sdf(z):
        p=np.stack([px,py,2.7-z],axis=-1)@r
        q=np.sqrt(p[:,0]**2+p[:,1]**2)
        radius=.92
        tube=.24
        return np.sqrt((q-radius)**2+p[:,2]**2)-tube
    for _ in range(52):
        d=sdf(t)
        t+=np.clip(d,0,.42)
    hits=(sdf(t)<.0015)&(t<5.5)
    p=np.stack([px[hits],py[hits],2.7-t[hits]],axis=-1)@r
    q=np.sqrt(p[:,0]**2+p[:,1]**2)
    n=normalize(np.stack([p[:,0]*(q-.92)/np.maximum(q,.0001),p[:,1]*(q-.92)/np.maximum(q,.0001),p[:,2]],axis=-1)@r.T)
    L=normalize(np.array([-.5,.6,.8],np.float32));L2=normalize(np.array([.7,-.5,.25],np.float32))
    V=np.array([0,0,1],np.float32)
    R=2*n*n[:,2,None]-V
    diffuse=np.maximum(n@L,0)
    # elongated reflection strip, broad reflected sky, dark polished substrate
    box=np.exp(-((R[:,0]+.32)/.34)**2-((R[:,1]-.48)/.55)**2)*np.maximum(R[:,2],0)
    strip=np.exp(-((R[:,0]-.68)/.12)**2-((R[:,1]+.15)/.68)**2)
    rim=np.power(1-np.clip(n[:,2],0,1),2.2)
    reflected=np.maximum(n@L2,0)**3
    shade=rgb(11,13,18)+diffuse[:,None]*rgb(10,14,22)+box[:,None]*rgb(40,62,91)+strip[:,None]*rgb(37,46,58)+rim[:,None]*rgb(8,14,24)+reflected[:,None]*rgb(5,10,17)
    # Fine, directionally anisotropic machining is visible only in highlights.
    angle=np.arctan2(p[:,1],p[:,0])
    micro=(np.sin(angle*412+p[:,2]*110)*.5+np.sin(p[:,2]*410)*.5)
    shade+=micro[:,None]*(box+strip)[:,None]*1.5
    bg=background[mask];bg[hits]=shade
    background[mask]=bg
    # atmospheric fade into the text plane and lower edge
    fade=np.clip((v-.39)/.22,0,1);fade=fade*fade*(3-2*fade)
    neutral=rgb(13,15,20)+gauss(.36,.56,.65,.72)[...,None]*rgb(5,8,15)+gauss(.9,.94,.48,.34)[...,None]*rgb(9,13,24)
    out=neutral*(1-fade[...,None])+background*fade[...,None]
    save("nocturne.jpg",out)

def atelier():
    # Soft-ribbed porcelain relief: an analytic height field with nonperiodic
    # draped folds. Shape is lit, not a repeated overlay or line-pattern.
    a=(u-.72)*1.7; b=(v-.87)*1.9
    theta=np.arctan2(b,a)
    rr=np.sqrt(a*a+b*b)
    # A fan of carved folds flows into a smooth lower-right basin.
    bend=theta+1.25*rr+.18*np.sin(theta*2)
    ridge=.5+.5*np.cos(11*bend+2.7*rr)
    envelope=gauss(.92,.91,.67,.33)*np.clip((v-.42)/.28,0,1)
    envelope=envelope*envelope*(3-2*np.minimum(envelope,1))
    height=(ridge**2*.045+.06*np.exp(-(rr*2.3)**2))*envelope
    dy,dx=np.gradient(height,1/H,1/W)
    n=normalize(np.stack([-dx,-dy,np.ones_like(dx)],axis=-1))
    light=normalize(np.array([-.5,-.65,1.1],np.float32))
    nl=np.clip(n@light,0,1)
    # Soft diffuse with ambient occlusion in the troughs.
    intensity=(nl-light[2])*20*envelope-7*(1-ridge)*envelope
    base=rgb(239,236,228)+gauss(.2,.08,.84,.57)[...,None]*rgb(12,12,10)-gauss(.85,.98,.75,.4)[...,None]*rgb(12,13,15)
    tone=base+intensity[...,None]*rgb(1,.92,.8)
    spec=np.maximum(n@normalize(light+np.array([0,0,1],np.float32)),0)**9
    tone+=spec[...,None]*envelope[...,None]*rgb(3.6,3.4,3.1)
    save("atelier.jpg",tone)

def widescreen(name, base):
    # Composite a scene onto a wide studio plate with continuous luminance.
    # The left edge is blended, not a hard crop at the reading column.
    w,h=1600,1000
    art=Image.open(ROOT/name).convert("RGB").resize((700,1050),Image.Resampling.LANCZOS)
    art=np.asarray(art,dtype=np.float32)[50:,:]
    gy,gx=np.mgrid[0:h,0:w].astype(np.float32)
    field=np.broadcast_to(np.array(base,dtype=np.float32),(h,w,3)).copy()
    fade=np.clip(np.arange(700,dtype=np.float32)/310,0,1)
    fade=fade*fade*(3-2*fade)
    field[:,900:]=field[:,900:]*(1-fade[None,:,None])+art*fade[None,:,None]
    Image.fromarray(np.uint8(np.clip(field,0,255))).save(ROOT/name.replace(".jpg","-wide.jpg"),quality=92,subsampling=0,optimize=True)

def companion(name,new_name,base,scale):
    arr=np.asarray(Image.open(ROOT/name).convert("RGB"),dtype=np.float32)
    luminance=arr@np.array([.2126,.7152,.0722],dtype=np.float32)
    # Translate the signed scene contrast into the sibling material, keeping
    # coherent form while changing the photographic exposure and finish.
    tone=np.array(base,dtype=np.float32)+(luminance-luminance[0,0])[...,None]*np.array(scale,dtype=np.float32)
    Image.fromarray(np.uint8(np.clip(tone,0,255))).save(ROOT/new_name,quality=92,subsampling=0,optimize=True)

if __name__=="__main__":
    ROOT.mkdir(exist_ok=True)
    nocturne()
    atelier()
    companion("nocturne.jpg","nocturne-light.jpg",[239,241,243],[-1.2,-1.12,-1.0])
    companion("atelier.jpg","atelier-dark.jpg",[35,31,26],[-1.17,-1.05,-.91])
    widescreen("nocturne.jpg",[18,22,31])
    widescreen("atelier.jpg",[247,242,232])
    widescreen("nocturne-light.jpg",[243,243,240])
    widescreen("atelier-dark.jpg",[41,37,31])
