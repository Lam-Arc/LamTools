import { expect, it, vi } from 'vitest'
import { applyTrayNetworkAction, trayDownloads, trayProxy } from '@/tray/mainSource'
import { traySections } from '@/tray/model'

it('retains the three exact secondary sections', () => {
  expect(traySections.map(value => value.title)).toEqual(['会话', '代理', '下载'])
})
it('does not invent downloads or expose URLs and keeps actual progress and pause state', () => {
  expect(trayDownloads(undefined)).toBeNull()
  expect(trayDownloads([
    { gid: 'A', filename: '语音', status: 'active', completedLength: '34', totalLength: '50', url: 'must not be copied' },
    { gid: 'B', status: 'paused', completedLength: '0', totalLength: '0' },
    { gid: 'C', status: 'complete', completedLength: '10', totalLength: '10' },
  ])).toEqual([
    { gid: 'A', status: 'active', name: '语音', percent: 68 },
    { gid: 'B', status: 'paused', name: '文件下载', percent: null },
  ])
})
it('uses the current selectable proxy group and existing measured latency only', () => {
  const value = trayProxy(true, { mode: 'rule', proxies: {
    GLOBAL: { type: 'Selector', now: 'JP', all: ['JP'] },
    Primary: { type: 'Selector', now: 'Auto', all: ['Auto', 'SG'] },
    Auto: { type: 'URLTest', now: 'HK', all: ['HK', 'SG'] },
    HK: { history: [{delay: 41}] }, SG: { history: [{delay: 0}] },
  } })
  expect(value).toEqual({ running: true, group: 'Primary', node: 'HK', nodes: [
    { name: 'Auto', selected: true, delay: 41 }, { name: 'SG', selected: false, delay: null },
  ] })
})
it('routes actions to the existing operations without changing the Windows system proxy', async () => {
  const rpc = vi.fn(async () => ({}))
  await applyTrayNetworkAction(rpc, { type: 'proxy', enabled: true })
  await applyTrayNetworkAction(rpc, { type: 'node', group: '测试组', name: '日本' })
  await applyTrayNetworkAction(rpc, { type: 'download', gid: 'P', action: 'pause' })
  await applyTrayNetworkAction(rpc, { type: 'download', gid: 'P', action: 'resume' })
  expect(rpc.mock.calls).toEqual([
    ['easynet.proxy.start', {}],
    ['easynet.proxy.select', {group: '测试组', name: '日本'}],
    ['easynet.transfer.action', {gid: 'P', action: 'pause'}],
    ['easynet.transfer.action', {gid: 'P', action: 'resume'}],
  ])
})
