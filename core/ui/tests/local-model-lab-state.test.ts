import { describe, expect, it } from 'vitest'
import { createLocalModelLab } from '../src/demo/local-model-lab-state'

describe('isolated local model experience fixture', () => {
  it('does not advance download on polling, pauses actual elapsed simulation, resumes and preserves imported models', async () => {
    let time = 0
    const lab = createLocalModelLab(() => time)
    const call = (action: string, requestData = {}) => lab.call({action, requestData}) as Promise<any>
    const rows = async () => (await call('library_status')).library
    const ref = (await call('library_import')).imported[0]
    const download = (await call('library_download')).download
    expect(download.ref).not.toBe(ref)
    for (let i = 0; i < 20; i++) await call('status')
    expect((await rows())[1].files[0].completedBytes).toBe(0)
    time += 3000
    await call('library_transfer', {ref:download.ref,gid:download.files[0].gid,operation:'pause'})
    const before=(await rows())[1].files[0].completedBytes
    expect(before).toBe(6000000000)
    time+=20000
    expect((await rows())[1].files[0].completedBytes).toBe(before)
    await call('library_transfer',{ref:download.ref,gid:download.files[0].gid,operation:'resume'})
    time+=6000
    expect((await rows())[1].acquisition).toBe('ready')
    await call('library_download')
    expect((await rows())[1].acquisition).toBe('ready')
    expect((await rows())[0].ref).toBe(ref)
    expect((await rows())[0].path).not.toBe((await rows())[1].path)
  })
  it('fails only explicit operation, then retries and verifies lifecycle', async () => {
    let time=0
    const lab=createLocalModelLab(()=>time)
    const ref=(await lab.call({action:'library_import'}) as any).imported[0]
    await lab.call({action:'library_configure',requestData:{ref}})
    await lab.call({action:'status'},()=>{throw Error('poll must not consume failure')})
    await lab.call({action:'deploy'},()=>true)
    time+=2000
    expect((await lab.call({action:'status'}) as any).retryable).toBe(true)
    await lab.call({action:'retry'})
    time+=2000
    expect((await lab.call({action:'status'}) as any).active.ref).toBe(ref)
    await lab.call({action:'verify'})
    time+=1000
    expect((await lab.call({action:'status'}) as any).check.state).toBe('passed')
    await lab.call({action:'stop'})
    expect((await lab.call({action:'status'}) as any).active).toBe(null)
  })
  it('simulates failed record removal and partial physical deletion without hiding the retained path', async () => {
    const lab=createLocalModelLab()
    const ref=(await lab.call({action:'library_import'}) as any).imported[0]
    const rows=async ()=>(await lab.call({action:'library_status'}) as any).library
    const path=(await rows())[0].path
    await expect(lab.call({action:'library_remove',requestData:{ref,deleteFiles:false}},()=>true)).rejects.toThrow()
    expect((await rows()).length).toBe(1)
    expect(await lab.call({action:'library_remove',requestData:{ref,deleteFiles:true}},()=>true)).toEqual({ok:true,retainedCopies:[path]})
    expect(await rows()).toEqual([])
  })

})
