import { listen } from '@tauri-apps/api/event'
import { getCurrentWindow } from '@tauri-apps/api/window'
import { game, type Spec } from './desktop-play-engine'
import './desktop-play.css'
const title = document.querySelector<HTMLElement>('#title')!
const status = document.querySelector<HTMLElement>('#status')!
const board = document.querySelector('canvas')!
const ctx = board.getContext('2d')!
let current: ReturnType<typeof game> | undefined
let scene = '', timer = 0, focused = false
const keys = new Set(['ArrowLeft','ArrowRight','ArrowDown','ArrowUp',' ','Enter'])
function paint() {
  if(!current)return
  const {board:grid,current:piece,x,y,lines,over}=current.state()
  ctx.fillStyle='#101520';ctx.fillRect(0,0,board.width,board.height)
  ctx.strokeStyle='#202938'
  const tile=(col:number,row:number,color:string)=>{
    ctx.strokeRect(col*22,row*22,22,22)
    if(color){ctx.fillStyle=color;ctx.fillRect(col*22+1,row*22+1,20,20)}
  }
  grid.forEach((row,r)=>row.forEach((color,c)=>tile(c,r,color)))
  if(!over)piece.cells.forEach(([dx,dy])=>tile(x+dx,y+dy,piece.color))
  const label=over?'结束 · Enter 重开':!focused?'点击棋盘开始':('已消行 '+lines)
  if(status.textContent!==label)status.textContent=label
}
function close(){focused=false;clearInterval(timer);void getCurrentWindow().close()}
document.querySelector('button')!.addEventListener('click',close)
board.addEventListener('click',()=>{board.focus({preventScroll:true});focused=document.hasFocus();paint()})
window.addEventListener('blur',()=>{focused=false;paint()})
window.addEventListener('keydown',e=>{
  if(e.key==='Escape'){e.preventDefault();close();return}
  if(!focused || document.activeElement!==board || !keys.has(e.key))return
  e.preventDefault()
  if(e.key===' ' && e.repeat)return
  current?.input(e.key);paint()
})
void listen<{id:string;spec:Spec}>('desktop-play://scene',({payload})=>{
  if(payload.id===scene)return
  scene=payload.id;focused=false;clearInterval(timer)
  const spec=payload.spec
  current=game(spec)
  title.textContent=spec.title
  board.width=spec.cols*22;board.height=spec.rows*22
  paint()
  timer=window.setInterval(()=>{
    if(focused && document.hasFocus()){current?.input('ArrowDown');paint()}
  },spec.tick_ms)
})
