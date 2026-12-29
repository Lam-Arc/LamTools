<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, provide, ref } from 'vue'
import DevicePairingSheet from '@/components/DevicePairingSheet.vue'
import DeviceConnectionCard from '@/components/DeviceConnectionCard.vue'
import SundaySwitch from '@/components/SundaySwitch.vue'
import { errorFeedbackKey } from '@/helpers/errorFeedback'

const home = ref(true), hosting = ref(true), more = ref(false), auto = ref(false)
const screen = ref<'connect'|'local'>('connect'), mobile = ref(innerWidth < 750)
const dialog = ref<HTMLDialogElement>(), code = ref(''), ticket = ref(''), copied = ref(false)
const busy = ref(false), status = ref(''), error = ref(''), pending = ref(false), paired = ref(false)
const failNext = ref(false), qrFailed = ref(false), generation = ref(0), notice = ref('')
const feedback = ref('')
provide(errorFeedbackKey, (draft:string) => { feedback.value = draft; notice.value = '已在本页生成打码反馈草稿（未发送）' })
// Deliberately invalid, entirely synthetic ticket and non-scannable SVG.
const demoCode = 'sunday3:LAB-ONLY-NOT-A-REAL-PAIRING-TICKET'
const demoQr = '<svg xmlns="http://www.w3.org/2000/svg" width="232" height="232" viewBox="0 0 232 232"><rect width="232" height="232" fill="white"/><rect x="12" y="12" width="208" height="208" rx="16" fill="none" stroke="#757575" stroke-dasharray="8 8"/><text x="116" y="102" text-anchor="middle" font-size="20" fill="#242424">DEMO</text><text x="116" y="130" text-anchor="middle" font-size="13" fill="#242424">NOT SCANNABLE</text></svg>'
let timer: ReturnType<typeof setTimeout> | undefined
function cancelTimer(){ if(timer) clearTimeout(timer); timer=undefined; busy.value=false }
function delay(fn:()=>void){cancelTimer();busy.value=true;timer=setTimeout(()=>{timer=undefined;busy.value=false;fn()},650)}
function resize(){mobile.value=innerWidth<750}
onMounted(()=>window.addEventListener('resize',resize))
onBeforeUnmount(()=>{cancelTimer();window.removeEventListener('resize',resize)})
function generate(){ error.value='';qrFailed.value=false;copied.value=false;ticket.value='';status.value='正在准备二维码…';delay(()=>{status.value='';if(screen.value==='local'&&failNext.value){failNext.value=false;qrFailed.value=true;return}ticket.value=demoCode+'-'+(++generation.value)}) }
async function open(which:'connect'|'local'){cancelTimer();screen.value=which;home.value=false;code.value='';error.value='';status.value='';feedback.value='';copied.value=false;await nextTick();dialog.value?.showModal();if(hosting.value&&(which==='local'||!mobile.value))generate()}
function reset(){cancelTimer();home.value=true;qrFailed.value=false;error.value='';status.value='';feedback.value=''}
function close(){dialog.value?.close();reset()}
function onClosed(){if(!dialog.value?.open)reset()}
function pair(){if(busy.value)return;error.value='';status.value='正在连接示例设备…';delay(()=>{status.value='';if(failNext.value){failNext.value=false;error.value='示例设备暂时离线，请重新确认配对码并重试。';return}if(code.value.trim()!==demoCode && (!ticket.value || code.value.trim()!==ticket.value)){error.value='此体验页只接受页面提供的无效示例码，不会连接真实设备。';return}close();pending.value=true;notice.value='等待对方确认（模拟）'})}
function scan(){code.value=demoCode;status.value='模拟扫码已填入示例码；没有打开摄像头。'}
function decide(accepted:boolean){pending.value=false;paired.value=accepted;notice.value=accepted?'已配对示例设备':'已拒绝示例配对；可以重新申请'}
function copy(){copied.value=true;notice.value='模拟复制成功；未写入系统剪贴板'}
function setHost(value:boolean){hosting.value=value;if(!value){cancelTimer();ticket.value=''}}
</script>
<template>
  <main class="pair-lab" data-remote-connection>
    <header class="lab-bar"><a href="./coverage.html">‹ 返回体验站</a><div><strong>设备配对</strong><small>真实设备卡 / 配对页 · 全程模拟，不调用系统或设备服务</small></div><button type="button" data-pair-fail :aria-pressed="failNext" @click="failNext=!failNext">{{failNext?'下次操作失败':'模拟失败'}}</button></header>
    <section v-if="home" class="device-cards pair-home">
      <DeviceConnectionCard kind="computer" name="Sunday · 示例电脑" local-label="本机设备" :available="hosting" :status="hosting?'允许连接':'未允许连接'" more-label="本机更多操作" :expanded="more" @toggle-more="more=!more">
        <template #actions><button v-if="hosting" class="device-pill device-pill--primary" data-open-local-invite @click="open('local')">我的配对码</button><button v-else class="device-pill device-pill--primary" @click="setHost(true)">允许连接本机</button></template>
        <template #more><SundaySwitch :model-value="hosting" label="允许其他设备连接本机" @update:model-value="setHost">允许其他设备连接本机</SundaySwitch><SundaySwitch v-model="auto" label="启动时自动允许连接">启动时自动允许连接</SundaySwitch></template>
      </DeviceConnectionCard>
      <section v-if="pending" class="lab-pending" data-pair-pending><h3>确认这次配对？</h3><p>示例手机请求建立连接</p><div class="lab-actions"><button @click="decide(false)">拒绝</button><button @click="decide(true)">确认</button></div></section>
      <section class="device-cards__others"><div class="device-cards__toolbar"><h3>其他设备 <span>{{paired?1:0}}</span></h3><button class="home-add-trigger" data-open-add @click="open('connect')">添加设备</button></div>
        <DeviceConnectionCard v-if="paired" kind="mobile" name="Sunday · 示例手机" identity="示例设备" status="已配对" :available="true"><template #actions><button class="device-pill" @click="paired=false; notice='已移除示例设备'">移除示例设备</button></template></DeviceConnectionCard>
        <p v-else class="device-cards__empty">还没有其他已配对设备</p>
      </section>
      <p v-if="notice" role="status" class="lab-notice">{{notice}}</p>
    </section>
    <dialog ref="dialog" class="sunrise-host" @cancel.prevent="close" @close="onClosed">
      <DevicePairingSheet v-if="!home" v-model="code" :screen="screen" :mobile="mobile" name="Sunday · 示例电脑" :busy="busy" :ticket="ticket" :qr="ticket?demoQr:''" :copied="copied" :status="status" :error="error" @back="close" @copy="copy" @pair="pair" @scan="scan">
        <template #qrState>
          <p v-if="qrFailed" role="alert">二维码生成失败。<button type="button" data-pair-qr-retry @click="generate">重试</button></p>
          <button v-else-if="!ticket&&!busy" type="button" @click="hosting=true;generate()">显示配对码</button>
        </template>
        <p v-if="screen==='connect'"><button type="button" data-pair-fill :disabled="busy" @click="code=demoCode">填入无效示例码</button></p>
        <p v-if="screen==='local'&&copied">模拟复制成功，未写入剪贴板。</p>
        <button v-if="screen==='local'&&ticket" type="button" data-pair-renew :disabled="busy" @click="generate">重新生成</button>
        <pre v-if="feedback" class="lab-feedback">{{feedback}}</pre>
      </DevicePairingSheet>
    </dialog>
  </main>
</template>
<style scoped>
.pair-lab{min-height:100dvh;padding:16px;background:var(--theme-main-solid);color:var(--theme-main-text);box-sizing:border-box}
.lab-bar{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:22px}.lab-bar>div{text-align:center;flex:1;min-width:160px}.lab-bar small{display:block;font-size:12px;opacity:.72}.lab-bar a,.lab-bar button,.lab-actions button{font:inherit;font-size:13px;border:1px solid color-mix(in srgb,currentColor 18%,transparent);border-radius:14px;corner-shape:superellipse(2);padding:9px 12px;color:inherit;background:none;cursor:pointer;text-decoration:none}
.pair-home{max-width:680px;margin:0 auto}.lab-pending{padding:20px;text-align:center;border:1px solid color-mix(in srgb,currentColor 12%,transparent);border-radius:24px;corner-shape:superellipse(2);box-shadow:0 4px 10px #00000006,0 12px 28px #00000008}.lab-pending h3,.lab-pending p{margin:0 0 12px}.lab-actions{display:grid;grid-template-columns:minmax(0,382fr) minmax(0,618fr);gap:8px}.lab-actions button+button{background:var(--theme-main-text);color:var(--theme-main-solid)}.lab-notice{text-align:center;font-size:14px}.lab-feedback{max-width:100%;white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px;text-align:left}
@media(max-width:600px){.pair-lab{padding:12px}.lab-bar>div{order:3;flex-basis:100%}}
</style>
