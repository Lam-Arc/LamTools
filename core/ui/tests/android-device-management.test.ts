import { beforeEach, describe, expect, it, vi } from 'vitest'
import { invoke } from '@tauri-apps/api/core'
import {
  ensureRemote, mergeRuntimeDevices, readDeviceAliases, readDevices, readResumeTicket, readTicket,
  rememberDevice, removeRuntimeDevice, renameDeviceAlias, saveConnectedDevice, switchRuntimeDevice,
  reserveDesktopRemote,
} from '../android/app/remoteSession'
vi.mock('@tauri-apps/api/core', () => ({ invoke: vi.fn() }))
const api = vi.mocked(invoke)
const A='a'.repeat(64), B='b'.repeat(64), C='c'.repeat(64)
const ticket=(id:string)=>'sunday1:'+btoa(JSON.stringify({id,addrs:[]}))
let current:string
let broken=''
let calls:string[]
beforeEach(()=>{
  localStorage.clear(); sessionStorage.clear(); api.mockReset(); current=A; broken=''; calls=[]
  saveConnectedDevice(ticket(A),ticket(A),'PC'); rememberDevice(ticket(B),'PC')
  api.mockImplementation(async (cmd,args:any)=>{
    calls.push(cmd)
    if(cmd==='p2p_disconnect'){ current=''; return undefined }
    if(cmd==='p2p_connect'){
      if(current && current!==args.expectedPeer) throw Error('wrong existing peer')
      if(args.expectedPeer===broken) throw Error('dial failure')
      expect(args.ticket).toBe(ticket(args.expectedPeer))
      expect(args.connectAttempt).toBeTruthy()
      current=args.expectedPeer
      return {peer:current,resume:ticket(current),name:'PC'}
    }
    if(cmd==='p2p_status') return {connected:!!current,peer:current,view:current?'connected':'offline'}
    if(cmd==='p2p_revoke') return {ok:false}
    return undefined
  })
})
describe('Android independent device identities',()=>{
  it('lists saved and trusted without merging same hostname, alias survives refresh',()=>{
    expect(mergeRuntimeDevices([{id:C,name:'PC'}],[],readDevices(),{})).toHaveLength(3)
    expect(mergeRuntimeDevices([{id:C,name:'PC'}],[],readDevices(),{}).every(x=>x.identity)).toBe(true)
    renameDeviceAlias(A,'Constant'); renameDeviceAlias(B,'DEV'); rememberDevice(ticket(A),'PC')
    const rows=mergeRuntimeDevices([{id:C,name:'PC'}],[],readDevices(),readDeviceAliases())
    expect(rows.map(x=>x.name).sort()).toEqual(['Constant','DEV','PC'])
    expect(rows.every(x=>!x.identity)).toBe(true)
    expect(mergeRuntimeDevices([{id:C,name:'PC'}],[{id:A,name:'PC'}],readDevices(),readDeviceAliases()).map(x=>x.id)).not.toContain(A)
  })
  it('keeps all pairings with no eight-device cap',()=>{
    for(let i=0;i<12;i++)rememberDevice(ticket('extra'+i),'PC')
    expect(readDevices()).toHaveLength(14)
  })
  it('disconnects then exact-pinned dials, saves only authenticated destination',async()=>{
    await switchRuntimeDevice(B)
    expect(calls.slice(0,3)).toEqual(['p2p_disconnect','p2p_connect','p2p_status'])
    expect(readResumeTicket()).toBe(ticket(B)); expect(readDevices()).toHaveLength(2)
  })
  it('keeps previous preference and resumes it when destination dial fails',async()=>{
    broken=B
    await expect(switchRuntimeDevice(B)).rejects.toThrow('dial failure')
    expect(current).toBe(A); expect(readResumeTicket()).toBe(ticket(A))
    expect(calls.filter(x=>x==='p2p_connect')).toHaveLength(2)
  })
  it('blocks second switch and ambient reconnection while explicit switch is pending',async()=>{
    const pending=switchRuntimeDevice(B)
    await expect(switchRuntimeDevice(A)).rejects.toThrow()
    expect(await ensureRemote()).toBeNull()
    await pending
    expect(current).toBe(B)
  })
  it('removes saved-only other PC without disconnecting active PC',async()=>{
    renameDeviceAlias(B,'DEV')
    expect(await removeRuntimeDevice(B,A)).toBe(false)
    expect(calls).toEqual(['p2p_revoke']); expect(current).toBe(A)
    expect(readTicket()).toBe(ticket(A)); expect(readDevices().map(x=>x.id)).toEqual([A])
    expect(readDeviceAliases()[B]).toBeUndefined()
  })
  it('removes active saved-only PC, clears preference, leaves other device',async()=>{
    expect(await removeRuntimeDevice(A,A)).toBe(true)
    expect(calls).toContain('p2p_disconnect'); expect(current).toBe('')
    expect(readTicket()).toBe(''); expect(readResumeTicket()).toBe('')
    expect(readDevices().map(x=>x.id)).toEqual([B])
  })
  it('switches to local without forgetting paired PCs',async()=>{
    await switchRuntimeDevice('local')
    expect(readDevices()).toHaveLength(2); expect(readTicket()).toBe(''); expect(current).toBe('')
  })
  it('cancels an already issued ambient dial before switching and fences its stale result',async()=>{
    current=''
    let finish!: (value:unknown)=>void
    let issued!: ()=>void
    const began = new Promise<void>(resolve=>{ issued=resolve })
    const normal = api.getMockImplementation()!
    api.mockImplementation(async (cmd,args:any)=>{
      if(cmd==='p2p_connect' && args.expectedPeer===A){
        calls.push(cmd)
        return new Promise(resolve=>{finish=resolve;issued()})
      }
      if(cmd==='p2p_cancel_connect_attempt'){
        calls.push(cmd)
        expect(args.connectAttempt).toBeTruthy()
        // Simulate a native result which was already published just before cancellation.
        finish({peer:A,resume:ticket(A),name:'PC'})
        return {cancelled:true}
      }
      return normal(cmd,args)
    })
    const old=ensureRemote()
    await began
    await switchRuntimeDevice(B)
    expect(await old).toBeNull()
    expect(calls).toEqual(['p2p_status','p2p_connect','p2p_cancel_connect_attempt','p2p_disconnect','p2p_connect','p2p_status','connection_service_set'])
    expect(current).toBe(B);expect(readResumeTicket()).toBe(ticket(B))
  })
  it('does not disturb a live desktop ownership reservation',async()=>{
    const owner=reserveDesktopRemote(A)
    expect(owner).toBeTruthy()
    try { await expect(switchRuntimeDevice(B)).rejects.toThrow(); expect(calls).toEqual([]) }
    finally { owner?.release() }
  })
  it('does not route ambient reconnect to some other connected identity',async()=>{
    current=B
    expect(await ensureRemote()).toBeNull()
    expect(readResumeTicket()).toBe(ticket(A)); expect(calls).toEqual(['p2p_status'])
  })
})
