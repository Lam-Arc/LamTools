import test from 'node:test'
import assert from 'node:assert/strict'
import { game } from '../src/desktop-play-engine.ts'
const spec = {
  title:'test', cols:6, rows:12, tick_ms:600,
  pieces:[{color:'#70cdff',cells:[[0,0],[1,0],[2,0],[3,0]]}]
}
test('arrows change positions, rotation changes geometry, and drop locks',()=>{
  const g=game(spec)
  const x=g.state().x
  g.input('ArrowLeft')
  assert.equal(g.state().x,x-1)
  g.input('ArrowRight')
  assert.equal(g.state().x,x)
  g.input('ArrowUp')
  assert.ok(g.state().current.cells.every(p=>p[0]===0))
  g.input('ArrowDown')
  assert.equal(g.state().y,1)
  g.input(' ')
  assert.equal(g.state().board.flat().filter(Boolean).length,4)
})
test('a complete row is cleared; unknown key never acts',()=>{
  const g=game({...spec,pieces:[{color:'#70cdff',cells:[[0,0]]}]})
  g.input('Invalid');assert.equal(g.state().y,0)
  for(let i=0;i<6;i++) {
    const delta=i-g.state().x
    for(let j=0;j<Math.abs(delta);j++)g.input(delta>0?'ArrowRight':'ArrowLeft')
    g.input(' ')
  }
  assert.equal(g.state().lines,1)
  assert.equal(g.state().board.flat().filter(Boolean).length,0)
})
test('stack tops out and Enter resets',()=>{
  const g=game(spec);for(let i=0;i<24;i++)g.input(' ')
  assert.equal(g.state().over,true)
  g.input('Enter')
  assert.equal(g.state().over,false);assert.equal(g.state().board.flat().filter(Boolean).length,0)
})
