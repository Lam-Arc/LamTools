import type { CoreAttachment } from '@/types'
import type { LamToolsTransport, TransportHttpResponse, TransportRequest } from '@/transport'
import type { PreviewResolver } from '@/preview/PreviewLightbox.vue'

// Browser-local fixtures only. No requests leave this transport or access the host.
const assets = new Map<string, { attachment: CoreAttachment; blob: Blob }>()
const urls = new Set<string>()
const encode = new TextEncoder()
function json(status:number, value:unknown): TransportHttpResponse { return {status,headers:{'content-type':'application/json'},body:encode.encode(JSON.stringify(value))} }
function lookup(path:string) { return [...assets.values()].find(a=>a.attachment.path===path) }
export function registerDemoFile(file:File, status:CoreAttachment['status']='uploaded'): CoreAttachment {
  const id=crypto.randomUUID(), mime=file.type||'application/octet-stream'
  const preview_type=mime.startsWith('image/')?'image':mime.startsWith('video/')?'video':mime.startsWith('audio/')?'audio':mime==='application/pdf'?'pdf':mime.startsWith('text/')?'text':'external'
  const attachment:CoreAttachment={id,filename:file.name,path:`/ui-lab/${id}/${file.name}`,mime_type:mime,size:file.size,preview_type,status}
  assets.set(id,{attachment,blob:file});return attachment
}
export function sampleFiles() {
  const svg='<svg xmlns="http://www.w3.org/2000/svg" width="960" height="640" viewBox="0 0 960 640"><rect width="960" height="640" fill="#e5e9ee"/><circle cx="480" cy="320" r="180" fill="#899eaf"/><circle cx="480" cy="320" r="120" fill="#dce4e8"/><path d="M340 400L480 210l140 190z" fill="#344f63"/></svg>'
  return [registerDemoFile(new File([svg],'示例图片.svg',{type:'image/svg+xml'})),registerDemoFile(new File(['# 学习计划\n\n- 高等数学\n- 数字信号处理\n- 英语复习'],'学习计划.md',{type:'text/markdown'})),registerDemoFile(new File(['科目,时长\n高等数学,45\n英语,30'],'本周课程.csv',{type:'text/csv'}))]
}
export const demoTransport:LamToolsTransport={async connect(){},close(){},async request<T>(request:TransportRequest){
  if(request.kind!=='http')return json(404,{detail:'仅体验站本地模拟'}) as T
  const u=new URL(request.path,'https://demo.invalid'), match=u.pathname.match(/^\/attachments\/([^/]+)\/(preview|download)$/)
  const asset=match?assets.get(decodeURIComponent(match[1])):lookup(u.searchParams.get('path')||'')
  if(!asset)return json(404,{detail:'示例文件不存在'}) as T
  if(match?.[2]==='preview'||u.pathname==='/files/resolve-reference')return json(200,{path:asset.attachment.path}) as T
  if(match?.[2]==='download'||u.pathname==='/files/read-reference'||u.pathname.endsWith('/file'))return {status:200,headers:{'content-type':asset.attachment.mime_type},body:new Uint8Array(await asset.blob.arrayBuffer())} as T
  return json(404,{detail:'体验站不执行真实系统操作'}) as T
},send(){},subscribe(){return ()=>{}},onState(handler){handler('connected');return ()=>{}},getState(){return 'connected'}}
export const demoResolver:PreviewResolver=async target=>{
  const asset=target.kind==='file'?lookup(target.path):undefined
  if(!asset)return {mode:'unsupported',title:'预览',reason:'此文件不在本地示例中'}
  const {attachment:a,blob}=asset
  if(a.mime_type.startsWith('image/')||a.mime_type.startsWith('video/')||a.mime_type.startsWith('audio/')||a.mime_type==='application/pdf'||a.mime_type.startsWith('text/')){
    // Never display selected HTML or SVG in an active document context.
    if(a.mime_type==='text/html')return {mode:'unsupported',title:a.filename,reason:'HTML 文件仅提供下载'}
    const url=URL.createObjectURL(blob);urls.add(url);return {mode:'native',url,mime:a.mime_type,title:a.filename}
  }
  return {mode:'unsupported',title:a.filename,reason:'此文件类型需要产品本地转换器，网页体验站不执行系统操作'}
}
export function clearDemoUrls(){for(const url of urls)URL.revokeObjectURL(url);urls.clear();assets.clear()}

