import { describe, expect, it } from 'vitest'
import { groupAdjacentReceipts } from '../src/helpers/receiptGroups'

const messages = (...ids: string[]) => ids.map(id => ({ id }))
const lookup = (id: string) => id.startsWith('r:') ? { id, target: id.slice(2) } : undefined
const group = (...ids: string[]) => groupAdjacentReceipts(messages(...ids), lookup)
const shape = (ids: string[]) => group(...ids).map(r => r.receipts?.map(x => x.id) ?? r.message.id)

describe('adjacent Sunday receipt runs', () => {
  it('preserves empty and singleton timelines', () => {
    expect(group()).toEqual([])
    expect(shape(['r:a'])).toEqual([['r:a']])
    expect(shape(['user'])).toEqual(['user'])
  })
  it('combines consecutive delegation and outcome entries without removing any', () => {
    expect(shape(['r:delegation-a','r:stage-a','r:final-a','r:delegation-b'])).toEqual([['r:delegation-a','r:stage-a','r:final-a','r:delegation-b']])
  })
  it('uses real user, assistant, approval, question and error messages as barriers', () => {
    expect(shape(['r:a','user','r:b','assistant','r:c','approval','r:d','question','r:e','error','r:f'])).toEqual([['r:a'],'user',['r:b'],'assistant',['r:c'],'approval',['r:d'],'question',['r:e'],'error',['r:f']])
  })
  it('keeps the first key stable when a final outcome arrives and keeps targets independent', () => {
    const before = group('r:stage-a')[0]
    const after = group('r:stage-a','r:final-a','r:other')[0]
    expect(after.message.id).toBe(before.message.id)
    expect(after.receipts?.map(e => e.receipt.target)).toEqual(['stage-a','final-a','other'])
  })
})
