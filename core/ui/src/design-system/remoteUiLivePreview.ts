import { createApp, h, ref } from 'vue'
import AndroidRemoteDevices from '@/components/AndroidRemoteDevices.vue'
import SundayRemoteDesktop from '@/components/SundayRemoteDesktop.vue'
import { SUNDAY_LIGHT_THEME, themeToCSSVars } from '@/helpers/theme'
import type { TransportHttpRequest, TransportHttpResponse } from '@/transport/types'
import '@/styles/variables.css'

// Local dev-only preview. This bridge never opens a real remote desktop or sends input.
for (const [key, value] of Object.entries(themeToCSSVars(SUNDAY_LIGHT_THEME))) document.documentElement.style.setProperty(key, value)
if (/Android/i.test(navigator.userAgent)) {
  document.documentElement.style.setProperty('--mobile-header-offset', '22px')
  document.documentElement.style.setProperty('--native-safe-area-bottom', '16px')
}
const connected = 'demo-studio'
const devicesSource = {
  list: () => [
    { id: connected, name: '工作室电脑', ticket: '' },
    { id: 'demo-laptop', name: '笔记本电脑', ticket: '' },
  ],
  status: async () => ({ view: 'connected', peer: connected }),
}

const canvas = document.createElement('canvas')
canvas.width = 1280
canvas.height = 720
const ctx = canvas.getContext('2d')!
let hit = false
let notice = ''
// user:“测试画面加一个输入框，我看看键盘行为是否正常”+(输入框画在模拟远程帧中，只消费真实远控界面发来的输入命令)。
const textField = { x: 330, y: 350, width: 610, height: 54 }
const testButton = { x: 330, y: 436, width: 172, height: 44 }
let fieldFocused = false
let fieldText = ''
let fieldSelected = false
let preset = 'balanced'
let monitor: number | null = null
const displays = [{ id: 0, width: 2560, height: 1440, primary: true }, { id: 1, width: 1920, height: 1080, primary: false }]
function draw() {
  ctx.setTransform(canvas.width / 1280, 0, 0, canvas.height / 720, 0, 0)
  ctx.fillStyle = monitor === 1 ? '#27313f' : '#19233a'; ctx.fillRect(0, 0, 1280, 720)
  ctx.fillStyle = '#253f63'; ctx.fillRect(0, 495, 1280, 210)
  ctx.fillStyle = '#101824'; ctx.fillRect(0, 671, 1280, 49)
  ctx.fillStyle = '#0f1c2f'; ctx.beginPath(); ctx.roundRect(280, 116, 720, 420, 14); ctx.fill()
  ctx.fillStyle = '#294666'; ctx.fillRect(300, 143, 680, 45)
  ctx.fillStyle = '#92b6dc'; ctx.fillRect(320, 160, 125, 9)
  ctx.fillStyle = '#e3edf8'; ctx.font = '600 44px system-ui'; ctx.fillText('工作室电脑', 330, 280)
  ctx.fillStyle = '#a1b8d3'; ctx.font = '24px system-ui'; ctx.fillText('远程桌面界面预览 · 模拟画面', 332, 334)
  ctx.fillStyle = '#15243a'; ctx.beginPath(); ctx.roundRect(textField.x, textField.y, textField.width, textField.height, 8); ctx.fill()
  ctx.strokeStyle = fieldFocused ? '#a2d1ff' : '#6487ab'; ctx.lineWidth = fieldFocused ? 3 : 1.5; ctx.stroke()
  ctx.save()
  ctx.beginPath(); ctx.rect(textField.x + 12, textField.y + 3, textField.width - 24, textField.height - 6); ctx.clip()
  ctx.font = '24px system-ui'
  const visibleText = Array.from(fieldText).slice(-38).join('')
  const width = ctx.measureText(visibleText).width
  const left = textField.x + 15 + Math.min(0, textField.width - 34 - width)
  if (fieldSelected) { ctx.fillStyle = '#365b82'; ctx.fillRect(left, textField.y + 10, width, 34) }
  ctx.fillStyle = fieldText ? '#fff' : '#b3c8e0'
  ctx.fillText(visibleText || '点这里测试远程键盘', left, textField.y + 35)
  if (fieldFocused && !fieldSelected) { ctx.fillStyle = '#bddaff'; ctx.fillRect(left + width, textField.y + 12, 2, 30) }
  ctx.restore()
  ctx.fillStyle = hit ? '#2d634e' : '#365b82'; ctx.beginPath(); ctx.roundRect(testButton.x, testButton.y, testButton.width, testButton.height, 8); ctx.fill()
  ctx.fillStyle = '#fff'; ctx.font = '20px system-ui'; ctx.fillText(hit ? '已收到点按' : '点按测试', testButton.x + 16, testButton.y + 29)
  if (notice) { ctx.fillStyle = '#cce0ff'; ctx.fillText(notice, 332, 514, 610) }
}
let frame: Promise<Uint8Array>
function refreshFrame() {
  canvas.width = preset === 'data' ? 960 : preset === 'detail' ? 1920 : 1280
  canvas.height = canvas.width * 9 / 16
  draw()
  frame = new Promise((resolve) => canvas.toBlob(async blob => resolve(new Uint8Array(await blob!.arrayBuffer())), 'image/jpeg', .86))
}
refreshFrame()
function inBounds(point: { x: number; y: number }, box: typeof textField) {
  const x = point.x * 1280
  const y = point.y * 720
  return x >= box.x && x <= box.x + box.width && y >= box.y && y <= box.y + box.height
}
function writeField(value: string) {
  fieldText = Array.from((fieldSelected ? '' : fieldText) + value).slice(-240).join('')
  fieldSelected = false
}
function applyKeys(keys: string[]) {
  if (!fieldFocused) return '请先点击输入框'
  if (keys.join('+') === 'ctrl+a') {
    fieldSelected = fieldText.length > 0
    return '已收到 Ctrl+A'
  }
  if (keys.length !== 1) return '已收到快捷键：' + keys.join(' + ')
  const [key] = keys
  if (key === 'backspace') {
    fieldText = fieldSelected ? '' : Array.from(fieldText).slice(0, -1).join('')
    fieldSelected = false
    return '已收到退格'
  }
  if (key === 'enter') {
    fieldSelected = false
    return '已收到回车，内容未提交'
  }
  if (key === 'delete' && fieldSelected) writeField('')
  if (/^[a-z0-9]$/.test(key) || key === 'space') writeField(key === 'space' ? ' ' : key)
  return '已收到按键：' + key
}
async function send(request: TransportHttpRequest): Promise<TransportHttpResponse> {
  if (request.path.endsWith('/frame')) return { status: 200, headers: {}, body: await frame }
  let data: unknown = { state: 'active', engine: 'sunday-native', controlsVersion: 3 }
  if (request.path.endsWith('/stop')) {
    fieldText = notice = ''
    fieldFocused = fieldSelected = hit = false
    refreshFrame()
    data = { state: 'ended' }
  } else if (request.path.endsWith('/click')) {
    const cmd = JSON.parse(new TextDecoder().decode(request.body))
    if (cmd.op === 'display' || cmd.op === 'displays') {
      if (cmd.op === 'display') { monitor = cmd.monitor; preset = cmd.preset; refreshFrame() }
      data = { monitor, preset, displays }
    } else if (cmd.op === 'move') {
      // user:“我在看模拟机”+(模拟指针由前端绘制，移动不会伪装成点击或重复生成帧)。
      data = { ok: true }
    } else {
      if (cmd.op === 'text') {
        if (fieldFocused && typeof cmd.text === 'string') { writeField(cmd.text); notice = '已收到远程键盘输入' }
        else notice = '请先点击输入框'
      } else if (cmd.op === 'keys') {
        notice = applyKeys(cmd.keys)
      } else if (cmd.op === 'mouse' || (typeof cmd.x === 'number' && typeof cmd.y === 'number')) {
        if (!cmd.button || cmd.button === 'left') {
          const point = cmd.point ?? cmd
          fieldFocused = inBounds(point, textField)
          fieldSelected = false
          hit = inBounds(point, testButton)
          notice = fieldFocused ? '输入框已聚焦，请从底部「键盘」输入' : hit ? '已收到点按' : '已移出输入框'
        } else notice = '已收到右键'
      } else notice = cmd.op === 'desktop' ? '已触发「显示桌面」'
        : cmd.op === 'windows' ? '已触发「所有窗口」'
        : cmd.op === 'scroll' ? '已收到滚轮操作' : '已收到鼠标操作'
      refreshFrame()
      data = { ok: true }
    }
  }
  return { status: 200, headers: {}, body: new TextEncoder().encode(JSON.stringify(data)) }
}

createApp({
  setup() {
    const viewer = ref(location.hash === '#desktop')
    function setViewer(open: boolean) {
      viewer.value = open
      history.replaceState(null, '', location.pathname + location.search + (open ? '#desktop' : ''))
    }
    return () => [
      h(AndroidRemoteDevices, {
        peer: connected, devicesSource, suspended: viewer.value, style: viewer.value ? 'display:none' : '',
        onEnter: () => setViewer(true), onClose: () => {}, onManage: () => {},
      }),
      viewer.value && h(SundayRemoteDesktop, { paired: true, send, onClose: () => setViewer(false) }),
    ]
  },
}).mount('#app')
