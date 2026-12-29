from pathlib import Path
import numpy as np
from PIL import Image
from PIL.ImageDraw import Draw
N=512
rng=np.random.default_rng(251229)
out=Path("materials")
out.mkdir(exist_ok=True)
def normalize(x):
    return (x-x.mean())/max(x.std(),1e-6)
def smooth_periodic(n,sx,sy):
    f=np.fft.fftfreq(N)
    envelope=np.exp(-2*np.pi**2*(f[:,None]**2*sy**2+f[None,:]**2*sx**2))
    return normalize(np.fft.ifft2(np.fft.fft2(n)*envelope).real)
def save(name, field, strength):
    a=np.clip(np.abs(field)*strength,0,13)
    px=np.zeros((N,N,4),dtype=np.uint8)
    px[:,:,:3]=np.where(field[...,None]>0,255,0)
    px[:,:,3]=a.astype(np.uint8)
    Image.fromarray(px,"RGBA").save(out/f"{name}.png",optimize=True)
n=rng.normal(size=(N,N))
# Short paper fibers, fine pores; wraps seamlessly on both axes.
fiber=Image.new("L",(N,N),128)
d=Draw(fiber)
for _ in range(2480):
    x,y=rng.integers(0,N,2)
    dx=int(rng.integers(-8,9));dy=int(rng.integers(1,6))
    v=int(rng.choice([95,161]))
    for a in [-N,0,N]:
        for b in [-N,0,N]:
            d.line((int(x)+a,int(y)+b,int(x)+a+dx,int(y)+b+dy),fill=v,width=1)
save("paper",.55*normalize(np.asarray(fiber,dtype=float))+.45*smooth_periodic(n,.55,.8)+.23*smooth_periodic(n,9,9),4)
save("ceramic",.7*smooth_periodic(n,.8,.8)+.16*smooth_periodic(n,2,2)+.30*normalize(n),3)
y,x=np.indices((N,N))
# Cross-thread variation. Offset alternating ridges without a hard seam.
warp=np.sin(2*np.pi*x/4)*(.60+.34*np.cos(2*np.pi*y/8))
weft=np.sin(2*np.pi*y/4)*(.60-.34*np.cos(2*np.pi*x/8))
save("linen",.68*warp+.68*weft+.22*smooth_periodic(n,1,1),4)
save("brushed",.8*smooth_periodic(n,14,.35)+.16*smooth_periodic(n,3,2)+.12*normalize(n),4)

