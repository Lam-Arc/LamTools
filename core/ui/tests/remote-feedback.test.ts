import { readFileSync } from 'node:fs'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { invoke } from '@tauri-apps/api/core'
import AndroidRemoteConnect from '@/components/AndroidRemoteConnect.vue'
import { RemotePreparationFailure, remoteLinkDiagnostic, remoteDiagnosticError } from '@/helpers/remoteConnectionFeedback'
import { remoteAttemptId } from '@/core-app/androidRemoteFlow'

vi.mock('@tauri-apps/api/core', () => ({ invoke: vi.fn() }))
vi.mock('@tauri-apps/api/event', () => ({ listen: vi.fn(async () => () => {}) }))
vi.mock('@/helpers/openUrl', () => ({ openExternalUrl: vi.fn(async () => true) }))
vi.mock('@/helpers/clipboard', () => ({ copyText: vi.fn(async () => {}) }))

const native = vi.mocked(invoke)
const peer = 'a'.repeat(64)
const secret = 'sunday1:synthetic-resume-secret'
const device = {id:peer,name:'Private workstation name',ticket:secret}
const draft = () => document.querySelector<HTMLTextAreaElement>('dialog[open] textarea')!.value
const openReport = async (page: ReturnType<typeof mount>) => {
  await page.get('.error-feedback-trigger').trigger('click')
  await flushPromises()
  return draft()
}
beforeEach(() => {
  native.mockReset()
  vi.spyOn(document,'visibilityState','get').mockReturnValue('visible')
  window.__LAMTOOLS_APP_VERSION__ = '0.1.14'
})
afterEach(() => {
  vi.restoreAllMocks(); document.body.innerHTML = ''; delete window.__LAMTOOLS_APP_VERSION__
})

it('does not collapse exact preparation refusal into the generic historic error or send a report automatically', async () => {
  const page = mount(AndroidRemoteConnect, {props:{device,
    prepare:async()=>{throw new RemotePreparationFailure('reserve-link','background_native_dial_in_progress','设备正在后台重连，请等待连接完成后重试。')},
    complete:async()=>true}, attachTo:document.body})
  try {
    await flushPromises()
    expect(page.get('[role=alert]').text()).toContain('设备正在后台重连')
    expect(document.querySelector('dialog[open]')).toBeNull()
    const report = await openReport(page as unknown as ReturnType<typeof mount>)
    expect(report).toContain('reserve-link: background_native_dial_in_progress')
    expect(report).toContain('prepare: start')
    expect(report).toMatch(/\+\d+ms/)
    expect(report).toContain('Observed operation: Remote Desktop > select a saved computer > connect or retry')
    expect(report).toContain('Expected behavior: Open the selected')
    expect(report).not.toContain('Private workstation name')
    expect(report).not.toContain(peer)
    expect(report).not.toContain(secret)
    expect(native).not.toHaveBeenCalledWith('p2p_connect',expect.anything())
  } finally { page.unmount() }
})

it('captures actual native dial error and prior layer status, but hides ticket, identity, endpoint and secrets', async () => {
  native.mockRejectedValueOnce('Connection failed at 10.2.3.4:12345 ' + peer + ' ' + secret +
    ' api_key=fixture-secret [P2P_DIAG stage=dial; outcome=deadline; elapsedMs=1234; sourceChain=quic_authentication]')
  const page = mount(AndroidRemoteConnect,{props:{device, prepare:async()=>({state:'not-ready',diagnostic:
    remoteLinkDiagnostic({connected:false,connecting:true,peer,view:'connecting',reason:'transport_down',layers:{transport:false,device:'authenticated',core:'unavailable',session:'not_resumed'}},peer)} as const),
    complete:async()=>true},attachTo:document.body})
  try {
    await flushPromises()
    const report = await openReport(page as unknown as ReturnType<typeof mount>)
    expect(report).toContain('native-dial: start')
    expect(report).toContain('native-dial: native_error')
    expect(report).toContain('selectedPeerMatches=true')
    expect(report).toContain('transport_down')
    expect(report).toContain('stage=dial; outcome=deadline; elapsedMs=1234; sourceChain=quic_authentication')
    for(const privateValue of [peer,secret,'Private workstation name','10.2.3.4','fixture-secret']) expect(report).not.toContain(privateValue)
  } finally {page.unmount()}
})

it('preserves authenticated native result and handoff error as separate phases',async()=>{
  native.mockResolvedValueOnce({peer,resume:'sunday1:another-secret'})
  const page=mount(AndroidRemoteConnect,{props:{device,prepare:async()=> 'not-ready' as const,
    complete:async()=>{throw new RemotePreparationFailure('read-native-status','reservation_lost','准备连接期间设备或应用状态已变化，请重新打开远控。','connected=true; selectedPeerMatches=true')}},
    attachTo:document.body})
  try{
    await flushPromises()
    const report=await openReport(page as unknown as ReturnType<typeof mount>)
    expect(report).toContain('native-dial: authenticated-result')
    expect(report).toContain('handoff: start')
    expect(report).toContain('read-native-status: reservation_lost')
    expect(report).not.toContain('another-secret')
  }finally{page.unmount()}
})

it('new attempt replaces the old error trace and preserves native pairing/scanning intent',async()=>{
  native.mockResolvedValueOnce({ticket:'sunday3:invalid-but-formal'})
    .mockRejectedValueOnce('[P2P_DIAG stage=endpoint_wait; outcome=deadline; elapsedMs=60000]')
  const page=mount(AndroidRemoteConnect,{props:{prepare:async()=> 'not-ready' as const,complete:async()=>true},attachTo:document.body})
  try{
    await page.get('[data-remote-scan]').trigger('click')
    await flushPromises()
    const report=await openReport(page as unknown as ReturnType<typeof mount>)
    expect(report).toContain('camera: invitation-read')
    expect(report).toContain('stage=endpoint_wait; outcome=deadline; elapsedMs=60000')
    expect(report).toContain('scan computer QR code')
    expect(report).not.toContain('invalid-but-formal')
    expect(native).toHaveBeenCalledWith('p2p_connect',expect.objectContaining({pairingIntent:true,pairingAttempt:expect.any(String)}))
  }finally{page.unmount()}
})

it('does not log structured unknown fields or addresses',()=>{
  expect(remoteLinkDiagnostic({peer,reason:'private-sentinel',view:'private-host',layers:{device:'private-name'}},peer))
    .not.toContain('private')
  expect(remoteDiagnosticError('dial from [2001:db8::1]:65535 to 2001:db8::2 / ' + secret))
    .not.toMatch(/2001:db8|synthetic-resume-secret/)
  expect(remoteAttemptId()).toMatch(/^[0-9a-f]{32}$/)
})

it('the Android boot and viewer resolve one shared reservation module, not physical and aliased copies', () => {
  const boot = readFileSync('src/core-app/main-android.ts','utf8')
  const viewer = readFileSync('src/core-app/AndroidApp.vue','utf8')
  expect(boot).toContain("from '@/app/remoteSession.ts'")
  expect(viewer).toContain("from '@/app/remoteSession'")
  expect(boot).not.toContain("from '../../android/app/remoteSession.ts'")
})
