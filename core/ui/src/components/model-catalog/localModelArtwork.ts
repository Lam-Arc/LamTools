// User approved original marks and separately rendered 3D dot textures. Unknown models use a neutral file icon, never a fabricated mark.
const urls=import.meta.glob('@/assets/local-model-art/*.{svg,webp,png}',{eager:true,query:'?url',import:'default'}) as Record<string,string>
export function modelFamily(repo:string){
  const r=repo.toLowerCase()
  return r.includes('deepseek')?'deepseek':r.includes('llama')||r.startsWith('meta-llama/')?'meta':r.includes('qwen')||r.startsWith('strata-engine/')?'qwen':''
}
export function modelArt(repo:string,suffix:string){
  const key=modelFamily(repo)
  return key?Object.entries(urls).find(([path])=>path.endsWith('/'+key+suffix))?.[1]:undefined
}
