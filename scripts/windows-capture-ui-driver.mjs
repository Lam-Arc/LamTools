/** Real installed Tauri/WebView2 capture handoff; intercepted synthetic model only. */
import assert from 'node:assert/strict'
import {writeFileSync} from 'node:fs'
const [port, evidence] = process.argv.slice(2)
assert(/^\d{2,5}$/.test(port) && evidence)
const delay = ms => new Promise(r => setTimeout(r,ms))
const poll = async (fn, name, ms=20000) => {
  const end=Date.now()+ms
  while(Date.now()<end) {const v=await fn(); if(v)return v; await delay(150)}
  throw Error('Timed out: '+name)
}
const rows=async()=>await (await fetch('http://127.0.0.1:'+port+'/json/list',{signal:AbortSignal.timeout(2000)})).json()
const find=async name=>(await rows()).find(r=>{
  try {const u=new URL(r.url);return r.type==='page' && u.hostname==='tauri.localhost' && (name==='index.html'?['/','/index.html'].includes(u.pathname):u.pathname==='/'+name)}catch{return false}
})
const sessions=[]
async function connect(name) {
  const t=await poll(()=>find(name),name)
  const u=new URL(t.webSocketDebuggerUrl)
  assert(u.protocol==='ws:' && ['127.0.0.1','localhost'].includes(u.hostname) && u.port===port)
  const ws=new WebSocket(u); const pending=new Map(); let seq=0; let events=()=>{}
  sessions.push(ws)
  ws.addEventListener('message',e=>{
    const v=JSON.parse(e.data); if(v.id){const p=pending.get(v.id);if(!p)return;pending.delete(v.id);clearTimeout(p.timer);v.error?p.reject(Error(v.error.message)):p.resolve(v.result)}
    else events(v)
  })
  await new Promise((resolve,reject)=>{const timer=setTimeout(()=>reject(Error('CDP connect timeout '+name)),5000);ws.addEventListener('open',()=>{clearTimeout(timer);resolve()},{once:true});ws.addEventListener('error',()=>{clearTimeout(timer);reject(Error('CDP failed '+name))},{once:true})})
  function call(method,params={}){return new Promise((resolve,reject)=>{const id=++seq;const timer=setTimeout(()=>{pending.delete(id);reject(Error('CDP timeout '+method))},12000);pending.set(id,{resolve,reject,timer});ws.send(JSON.stringify({id,method,params}))})}
  async function ev(expression){const r=await call('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description||r.exceptionDetails.text);return r.result.value}
  async function click(sel){const p=await poll(()=>ev(`(()=>{const el=document.querySelector(${JSON.stringify(sel)});if(!el||el.disabled)return null;const r=el.getBoundingClientRect();return r.width&&r.height?{x:r.x+r.width/2,y:r.y+r.height/2}:null})()`),sel);for(const type of ['mousePressed','mouseReleased']) await call('Input.dispatchMouseEvent',{type,...p,button:'left',clickCount:1})}
  return {call,ev,click,events:f=>{events=f},ws}
}
const reqs=[];let failure=null
try {
  const main=await connect('index.html'), ping=await connect('ping.html')
  await poll(()=>ping.ev('Boolean(document.querySelector("#ping-app > .ping-surface"))'),'Ping overlay root')
  await ping.call('Network.enable',{maxPostDataSize:16*1024*1024})
  ping.events(event=>{if(event.method!=='Fetch.requestPaused')return;const p=event.params;(async()=>{
    const headers=[{name:'Access-Control-Allow-Origin',value:'*'},{name:'Access-Control-Allow-Headers',value:'content-type'},{name:'Access-Control-Allow-Methods',value:'POST, OPTIONS'}]
    if(p.request.method==='OPTIONS'){await ping.call('Fetch.fulfillRequest',{requestId:p.requestId,responseCode:204,responseHeaders:headers});return}
    assert.equal(p.request.method,'POST')
    const raw=p.request.postData || (await ping.call('Network.getRequestPostData',{requestId:p.networkId})).postData
    const payload=JSON.parse(raw);reqs.push(payload)
    const answer=reqs.length===1?'**Native capture**\n\n- fixture first':'**Follow-up**\n\n- fixture second'
    const body=JSON.stringify({delta:answer})+'\n'+JSON.stringify({done:true})+'\n'
    await ping.call('Fetch.fulfillRequest',{requestId:p.requestId,responseCode:200,responseHeaders:[...headers,{name:'Content-Type',value:'application/x-ndjson'}],body:Buffer.from(body).toString('base64')})
  })().catch(async e=>{failure=e;await ping.call('Fetch.failRequest',{requestId:p.requestId,errorReason:'Failed'}).catch(()=>{})})})
  await ping.call('Fetch.enable',{patterns:[{urlPattern:'*/api/core/quick/ask',requestStage:'Request'}]})
  // Invoke the real native command only; use the actual capture editor to submit.
  await main.ev('window.__TAURI_INTERNALS__.invoke("pet_ping_capture_open", {region:null})')
  const capture=await connect('capture.html')
  await poll(()=>capture.ev('Boolean(document.querySelector(".capture__canvas"))'),'native captured frame')
  await capture.click('.capture__input input')
  await capture.call('Input.insertText',{text:'QA capture first'})
  await capture.click('.capture__send')
  await poll(async()=>!(await find('capture.html')),'full-screen capture destroyed after ACK',10000)
  await poll(()=>ping.ev('document.querySelector(".quick-card strong") && Array.from(document.querySelectorAll(".quick-card__body strong")).some(x=>x.textContent==="Native capture")'),'real Markdown in Quick Answer')
  if(failure)throw failure
  assert.equal(reqs.length,1);assert.equal(reqs[0].text,'QA capture first');assert.match(reqs[0].image_url,/^data:image\//)
  assert(await ping.ev('Boolean(document.querySelector(".quick-card__body li"))'))
  await ping.click('.quick-card__followup textarea')
  await poll(()=>ping.ev('document.activeElement===document.querySelector(".quick-card__followup textarea")'),'follow-up keyboard focus')
  await ping.call('Input.insertText',{text:'QA follow-up'})
  await ping.click('.quick-card__followup button')
  await poll(()=>ping.ev('Array.from(document.querySelectorAll(".quick-card__body strong")).some(x=>x.textContent==="Follow-up")'),'follow-up rendered')
  if(failure)throw failure
  assert.equal(reqs.length,2);assert.equal(reqs[1].text,'QA follow-up');assert.equal(reqs[1].image_url,reqs[0].image_url);assert.deepEqual(reqs[1].history,[{question:'QA capture first',answer:'**Native capture**\n\n- fixture first'}])
  await ping.click('.quick-card__icon')
  await poll(()=>ping.ev('!document.querySelector(".quick-card")'),'Quick Answer closed')
  writeFileSync(evidence,JSON.stringify({native_capture_destroyed:true,quick_card_rendered_markdown:true,followup_focus:true,followup_reused_exact_image:true,followup_preserved_history:true,quick_card_closed:true,model:'intercepted synthetic response; no external call'},null,2))
  console.log('Packaged capture/handoff/follow-up fixture passed')
}finally{for(const s of sessions)s.close()}
