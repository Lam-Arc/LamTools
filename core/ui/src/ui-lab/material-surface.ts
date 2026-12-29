/** Lab-only physically inspired surface shader. Static CSS remains the fallback
 * on machines without WebGL2. It renders behind the UI; no layout or input work. */
const vertex=`#version 300 es
void main(){ vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2);gl_Position=vec4(p*2.-1.,0.,1.); }`
const fragment=`#version 300 es
precision highp float;
uniform vec2 resolution;
uniform float seconds;
uniform int material;
uniform vec3 albedo;
uniform float dark;
out vec4 outColor;
float h(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}
float noise(vec2 p){vec2 i=floor(p),f=fract(p);f=f*f*(3.-2.*f);return mix(mix(h(i),h(i+vec2(1,0)),f.x),mix(h(i+vec2(0,1)),h(i+1.),f.x),f.y);}
float fbm(vec2 p){return .57*noise(p)+.28*noise(p*2.03)+.15*noise(p*4.07);}
float surface(vec2 p){
  if(material==1){return .7*fbm(p*1.9)+.3*noise(p*vec2(.31,3.7));}
  if(material==2){return .74*fbm(p*.31)+.26*noise(p*1.8);}
  if(material==3){float a=cos(p.x*1.55),b=cos(p.y*1.55);return .5+.21*a*(.65+.35*b)+.21*b*(.65-.35*a)+.08*noise(p);}
  return .82*noise(p*vec2(.045,2.8))+.18*noise(p*.9);
}
void main(){
  vec2 uv=gl_FragCoord.xy/resolution; vec2 p=gl_FragCoord.xy*vec2(.78);
  float height=surface(p); float amount=material==2?.16:material==4?.09:.20;
  vec3 N=normalize(vec3(-amount*dFdx(height),-amount*dFdy(height),1));
  vec2 spot=vec2(.3+.32*sin(seconds*.105),.76+.15*cos(seconds*.073));
  vec3 L=normalize(vec3((spot-uv)*vec2(2.,1.5),.9));vec3 V=vec3(0,0,1),H=normalize(L+V);
  float NL=max(dot(N,L),0.),NV=max(dot(N,V),.001),NH=max(dot(N,H),0.),VH=max(dot(V,H),0.);
  float rough=material==1?.81:material==2?.25:material==3?.74:.37;
  float a2=pow(rough,4.);float denom=NH*NH*(a2-1.)+1.;float D=a2/max(3.14159265*denom*denom,.0001);
  float k=pow(rough+1.,2.)/8.;float G=NL/(NL*(1.-k)+k)*NV/(NV*(1.-k)+k);
  float F0=material==4?.28:.04;float F=F0+(1.-F0)*pow(1.-VH,5.);float spec=min(D*G*F/max(4.*NL*NV,.001),1.);
  if(material==4){spec*=.35+.65*exp(-pow((uv.y-spot.y)*1.7,2.));}
  float grain=(height-.5)*(dark>.5?.033:.024);
  float diffuse=(NL-.87)*(dark>.5?.095:.055);
  float lobe=spec*(dark>.5?.064:.035);
  vec3 tint=material==2?vec3(.86,1.,.94):material==4?vec3(.73,.86,1.):vec3(1.,.95,.85);
  vec3 color=albedo+vec3(grain+diffuse)+lobe*tint;
  outColor=vec4(clamp(color,0.,1.),1.);
}`
const mats:Record<string,number>={paper:1,ceramic:2,linen:3,brushed:4}
export function mountMaterialSurface(parent:HTMLElement,material:string,palette:string,dark:boolean):()=>void {
  const mat=mats[material];if(!mat||!/^#[0-9a-f]{6}$/i.test(palette))return ()=>{}
  const canvas=document.createElement('canvas');canvas.className='lab-material-plane';canvas.setAttribute('aria-hidden','true');
  Object.assign(canvas.style,{position:'absolute',inset:'0',width:'100%',height:'100%',pointerEvents:'none',zIndex:'-1'});
  const gl=canvas.getContext('webgl2',{alpha:false,antialias:false,depth:false,stencil:false,powerPreference:'low-power',preserveDrawingBuffer:false});
  if(!gl)return ()=>{}
  const compile=(kind:number,source:string)=>{const s=gl.createShader(kind);if(!s)return null;gl.shaderSource(s,source);gl.compileShader(s);if(!gl.getShaderParameter(s,gl.COMPILE_STATUS)){gl.deleteShader(s);return null}return s};
  const v=compile(gl.VERTEX_SHADER,vertex),f=compile(gl.FRAGMENT_SHADER,fragment),program=gl.createProgram();
  if(!v||!f||!program){if(v)gl.deleteShader(v);if(f)gl.deleteShader(f);if(program)gl.deleteProgram(program);return ()=>{}}
  gl.attachShader(program,v);gl.attachShader(program,f);gl.linkProgram(program);gl.deleteShader(v);gl.deleteShader(f);
  if(!gl.getProgramParameter(program,gl.LINK_STATUS)){gl.deleteProgram(program);return ()=>{}}
  gl.useProgram(program);const loc=(name:string)=>gl.getUniformLocation(program,name);
  gl.uniform1i(loc('material'),mat);gl.uniform1f(loc('dark'),dark?1:0);
  const rgb=[1,3,5].map(i=>parseInt(palette.slice(i,i+2),16)/255);gl.uniform3f(loc('albedo'),rgb[0],rgb[1],rgb[2]);
  const resolution=loc('resolution'),time=loc('seconds'),motion=matchMedia('(prefers-reduced-motion: reduce)');
  const vao=gl.createVertexArray();gl.bindVertexArray(vao);
  let frame=0,last=0,alive=true,renderCount=0;Object.defineProperty(canvas,"__labFrames",{get:()=>renderCount});
  const draw=(now:number)=>{if(!alive)return;const w=Math.max(1,Math.round(parent.clientWidth)),h=Math.max(1,Math.round(parent.clientHeight));const scale=Math.min(1.25,devicePixelRatio,Math.sqrt(1200000/(w*h)));const rw=Math.max(1,Math.round(w*scale)),rh=Math.max(1,Math.round(h*scale));if(canvas.width!==rw||canvas.height!==rh){canvas.width=rw;canvas.height=rh;gl.viewport(0,0,rw,rh)}gl.uniform2f(resolution,rw,rh);gl.uniform1f(time,motion.matches?0:now/1000);gl.drawArrays(gl.TRIANGLES,0,3);renderCount++;};
  const tick=(now:number)=>{if(!alive)return;if(!document.hidden&&!motion.matches&&now-last>=50){draw(now);last=now}if(!motion.matches&&!document.hidden)frame=requestAnimationFrame(tick)};
  const restart=()=>{cancelAnimationFrame(frame);if(!alive)return;if(!document.hidden){draw(performance.now());if(!motion.matches)frame=requestAnimationFrame(tick)}};
  const lost=(e:Event)=>{e.preventDefault();cleanup()};
  const observer=new ResizeObserver(()=>{if(!document.hidden)draw(performance.now())});
  const cleanup=()=>{if(!alive)return;alive=false;cancelAnimationFrame(frame);observer.disconnect();motion.removeEventListener('change',restart);document.removeEventListener('visibilitychange',restart);canvas.removeEventListener('webglcontextlost',lost);canvas.remove();gl.deleteVertexArray(vao);gl.deleteProgram(program);gl.getExtension('WEBGL_lose_context')?.loseContext();parent.removeAttribute('data-lab-rendered-material')};
  parent.prepend(canvas);parent.dataset.labRenderedMaterial=material;observer.observe(parent);canvas.addEventListener('webglcontextlost',lost);motion.addEventListener('change',restart);document.addEventListener('visibilitychange',restart);restart();return cleanup;
}
