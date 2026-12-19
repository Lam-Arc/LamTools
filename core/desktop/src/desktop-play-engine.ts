export type Cell = [number, number]
export type Piece = { color: string; cells: Cell[] }
export type Spec = { title: string; cols: number; rows: number; tick_ms: number; pieces: Piece[] }

export function game(spec: Spec, random = Math.random) {
  let board: string[][], current: Piece, x: number, y: number, lines: number, over: boolean
  let bag: Piece[]
  const empty = () => Array<string>(spec.cols).fill('')
  const fits = (cells: Cell[], px: number, py: number) =>
    cells.every(([dx, dy]) => px+dx >= 0 && px+dx < spec.cols && py+dy >= 0 &&
      py+dy < spec.rows && !board[py+dy][px+dx])
  function spawn() {
    if (!bag.length) {
      bag = [...spec.pieces]
      for (let i=bag.length-1;i>0;i--) {
        const j=Math.floor(random()*(i+1)); [bag[i],bag[j]]=[bag[j],bag[i]]
      }
    }
    current=bag.pop()!
    x=Math.floor((spec.cols-1-Math.max(...current.cells.map(c=>c[0])))/2); y=0
    over=!fits(current.cells,x,y)
  }
  function reset() {
    board=Array.from({length:spec.rows},empty); bag=[]; lines=0; over=false; spawn()
  }
  function move(dx: number,dy: number) {
    if (!fits(current.cells,x+dx,y+dy)) return false
    x+=dx;y+=dy;return true
  }
  function settle() {
    for (const [dx,dy] of current.cells) board[y+dy][x+dx]=current.color
    board=board.filter(row=>row.some(color=>!color))
    const removed=spec.rows-board.length
    lines+=removed
    while(board.length<spec.rows) board.unshift(empty())
    spawn()
  }
  function input(key: string) {
    if (key==='Enter') { if(over) reset(); return }
    if(over)return
    if(key==='ArrowLeft') move(-1,0)
    if(key==='ArrowRight') move(1,0)
    if(key==='ArrowDown' && !move(0,1)) settle()
    if(key===' ') { while(move(0,1)) {} settle() }
    if(key==='ArrowUp') {
      const width=Math.max(...current.cells.map(c=>c[0]))
      const rotated:Cell[]=current.cells.map(([dx,dy])=>[dy,width-dx])
      for (const [sx,sy] of [[0,0],[-1,0],[1,0],[-2,0],[2,0],[0,-1],[0,-2]]) {
        if(fits(rotated,x+sx,y+sy)) {
          current={...current,cells:rotated};x+=sx;y+=sy;break
        }
      }
    }
  }
  reset()
  return { input, state:()=>({board,current,x,y,lines,over}) }
}
