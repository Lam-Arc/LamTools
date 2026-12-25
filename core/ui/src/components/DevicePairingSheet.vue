<script setup lang="ts">
import ErrorFeedback from '@/components/ErrorFeedback.vue'
import SundayStatus from '@/components/SundayStatus.vue'
// 说明：(两端共用已确认的日出稿。这里只收集完整邀请；签发、扫码、批准和复制由各端原服务负责)。
import { computed, ref, useId, watch } from 'vue'
import { ArrowRight, Check, ChevronLeft, ChevronRight, CircleHelp, Copy, Monitor, QrCode, ScanLine, ShieldCheck } from 'lucide-vue-next'
import { t } from '@/i18n/index.ts'
import devices from './pairing-sunrise.svg?raw'

// 图像文档不一定能感知宿主的减弱动效设置，交给原生 picture 跟随系统实时选择。
const artUrl = (source: string) => 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(source)
const sunrise = artUrl(devices)
const still = artUrl(devices.replace(/<style>[\s\S]*?<\/style>/, ''))

const props = defineProps<{
  screen: 'connect' | 'local'
  mobile?: boolean
  busy?: boolean
  error?: string
  status?: string
  name?: string
  wallpaper?: string
  ticket?: string
  qr?: string
  copied?: boolean
}>()
const input = defineModel<string>({ default: '' })
const emit = defineEmits<{ back: []; scan: []; pair: []; copy: [] }>()
const codeId = useId()
const heading = ref<HTMLElement>()
const primary = ref<HTMLButtonElement>()
const code = ref<HTMLTextAreaElement>()
const pass = ref<HTMLInputElement>()
const help = ref(false)
const zoom = ref(false)
const incomplete = ref(false)
const brokenWallpaper = ref(false)
const diagnosticCopied = ref(false)
const diagnosticText = ref<HTMLTextAreaElement>()
watch(() => props.error, () => { diagnosticCopied.value = false })
async function copyDiagnostic() {
  if (!props.error?.includes('[P2P_DIAG ')) return
  try {
    await navigator.clipboard.writeText(props.error)
    diagnosticCopied.value = true
  } catch {
    diagnosticText.value?.focus()
    diagnosticText.value?.select()
  }
}
watch(() => props.wallpaper, () => { brokenWallpaper.value = false })
const connecting = computed(() => props.screen === 'connect')
const title = computed(() => connecting.value ? t('添加设备') : t('我的配对码'))
// QR is data, never markup in the webview. The native SVG remains unmodified.
const image = computed(() => props.qr && 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(props.qr))
watch(() => props.ticket, () => { zoom.value = false })
watch(input, () => { incomplete.value = false })
function submit() {
  if (props.busy) return
  // sunday1 is a resume address. A demo PIN must never enter the real pairing path.
  if (!/^sunday[23]:\S+$/i.test(input.value.trim())) {
    incomplete.value = true
    code.value?.focus()
    return
  }
  incomplete.value = false
  emit('pair')
}
function back() {
  if (zoom.value) zoom.value = false
  else if (help.value) help.value = false
  else emit('back')
}
defineExpose({
  focusHeading: () => heading.value?.focus({ preventScroll: true }),
  focusPrimary: () => primary.value?.focus({ preventScroll: true }),
  focusInput: () => code.value?.focus(),
  selectTicket: () => { pass.value?.focus({ preventScroll: true }); pass.value?.select() },
})
</script>

<template>
  <section class="sunrise" :class="{ 'is-pass': !connecting }" :data-pair-screen="screen">
    <header>
      <button type="button" class="round" :aria-label="t('返回')" data-pair-back @click="back">
        <ChevronLeft :size="24" aria-hidden="true" />
      </button>
      <h2 ref="heading" tabindex="-1">{{ title }}</h2>
      <button v-if="connecting" type="button" class="round" :aria-label="t('配对帮助')" :aria-expanded="help"
        @click="help = !help; zoom = false"><CircleHelp :size="21" aria-hidden="true" /></button>
    </header>
    <div v-if="help" class="help" role="note">
      <p>{{ t('在对方电脑的 Sunday 中，点本机卡片上的「我的配对码」。') }}</p>
      <p>{{ t('用手机或平板扫码，或复制完整配对码到另一台设备，再在出码电脑上确认。') }}</p>
      <button class="link" type="button" @click="help = false">{{ t('知道了') }}</button>
    </div>
    <div :class="connecting ? ['connect-layout', { duplex: !mobile }] : 'pass-layout'" :data-add-device="connecting ? '' : undefined">
      <div v-if="connecting && mobile" class="hero">
        <picture>
          <source media="(prefers-reduced-motion: no-preference)" :srcset="sunrise" />
          <img :src="still" alt="" width="414" height="275" draggable="false" />
        </picture>
        <h3>{{ t('连接其他设备') }}</h3>
        <p>{{ t('在对方电脑上打开「我的配对码」') }}</p>
      </div>
      <article v-else class="pass" :class="{ zoom }" :data-add-local="connecting ? '' : undefined">
        <!-- 说明：(只显示父级核过设备归属的静态缩略图，切换时替换整张图，解码失败保留同高空白底)。 -->
        <div v-if="!connecting && !zoom" class="landscape" data-pair-banner aria-hidden="true">
          <img v-if="wallpaper && !brokenWallpaper" :key="wallpaper" :src="wallpaper" alt=""
            decoding="async" draggable="false" @error="brokenWallpaper = true" />
        </div>
        <h3><Monitor :size="18" aria-hidden="true" />{{ connecting ? t('本机配对码') : name || t('这台电脑') }}</h3>
        <button v-if="ticket && image" type="button" class="qr" data-pair-qr
          :aria-label="zoom ? t('收起') : t('放大二维码')" :aria-expanded="zoom" @click="zoom = !zoom">
          <img :src="image" alt="" draggable="false" />
        </button>
        <slot name="qrState" />
        <template v-if="ticket">
          <p class="instruction">{{ t('请用另一台设备扫码，或复制下方配对码') }}</p>
          <div class="copyrow">
            <input ref="pass" type="text" readonly :value="ticket" :aria-label="t('本机配对码')" data-remote-ticket
              :spellcheck="false" autocomplete="off" dir="ltr" @focus="pass?.select()" />
            <button class="copy" type="button" data-p2p-copy :disabled="busy" :aria-label="copied ? t('已复制') : t('复制配对码')" aria-live="polite" @click="emit('copy')">
              <component :is="copied ? Check : Copy" :size="16" aria-hidden="true" />
              {{ copied ? t('已复制') : t('复制') }}
            </button>
          </div>
        </template>
      </article>
      <div v-if="connecting" class="actions">
        <picture v-if="!mobile">
          <source media="(prefers-reduced-motion: no-preference)" :srcset="sunrise" />
          <img class="link-device" data-link-device :src="still" alt="" width="414" height="275" draggable="false" />
        </picture>
        <button v-if="mobile" ref="primary" type="button" class="action" :disabled="busy" data-remote-scan
          @click="incomplete = false; emit('scan')"><ScanLine :size="23" aria-hidden="true" />{{ t('扫码配对') }}</button>
        <form :class="{ manual: !mobile }" @submit.prevent="submit">
          <label :for="codeId" :class="{ divider: mobile }">{{ mobile ? t('或输入对方的配对码') : t('输入对方配对码') }}</label>
          <div class="entry">
            <textarea :id="codeId" ref="code" v-model="input" rows="2" :disabled="busy" data-remote-ticket-input
              :aria-label="mobile ? t('配对码') : t('输入对方配对码')" :aria-invalid="incomplete" :placeholder="t('粘贴完整配对码')" dir="ltr"
              :spellcheck="false" autocapitalize="off" autocomplete="off" autocorrect="off" enterkeyhint="go"
              @keydown.enter.exact.prevent="!$event.isComposing && submit()" />
            <button type="submit" class="go" :disabled="busy || !input.trim()" :aria-label="t('配对')" data-pair-submit>
              <span v-if="!mobile">{{ t('配对') }}</span><ArrowRight :size="mobile ? 23 : 19" aria-hidden="true" />
            </button>
          </div>
        </form>
        <div class="feedback" aria-live="polite">
          <p v-if="incomplete" role="alert"><SundayStatus kind="error">{{ t('请输入电脑上显示的完整配对码。') }}</SundayStatus></p>
          <p v-else-if="error" role="alert"><SundayStatus kind="error">{{ error }}</SundayStatus> <ErrorFeedback area="Device pairing" :error="error" /></p>
          <p v-else-if="status" role="status"><SundayStatus :kind="busy ? 'loading' : 'notice'">{{ status }}</SundayStatus></p>
          <details v-if="error?.includes('[P2P_DIAG ')" data-p2p-diagnostic class="diagnostic">
            <summary>详细连接诊断</summary>
            <textarea ref="diagnosticText" readonly :value="error" rows="4" aria-label="连接诊断" />
            <button type="button" class="copy" data-p2p-copy-diagnostic @click="copyDiagnostic">{{ diagnosticCopied ? '已复制' : '复制诊断' }}</button>
          </details>
          <slot />
        </div>
        <button v-if="mobile" type="button" class="local" :disabled="busy"
          @click="help = true">
          <span class="badge"><QrCode :size="25" aria-hidden="true" /></span>
          <span><strong>{{ t('在哪里找到配对码？') }}</strong><small>{{ t('在电脑上出示，手机或平板扫码') }}</small></span>
          <ChevronRight :size="18" aria-hidden="true" />
        </button>
        <p v-else class="security"><ShieldCheck :size="16" aria-hidden="true" />{{ t('只与可信设备配对') }}</p>
      </div>
      <template v-else>
        <p v-if="error" role="alert"><SundayStatus kind="error">{{ error }}</SundayStatus></p>
        <p v-if="status && !copied" role="status"><SundayStatus :kind="busy ? 'loading' : 'notice'">{{ status }}</SundayStatus></p>
        <p v-if="ticket" class="security"><ShieldCheck :size="16" aria-hidden="true" />{{ t('仅向可信设备出示，配对后此码失效') }}</p>
        <slot />
      </template>
    </div>
  </section>
</template>

<style>
/* Native dialogs keep focus, Escape and the settings theme; no second overlay stack. */
dialog.sunrise-host {
  box-sizing:border-box; margin:auto; width:min(930px, calc(100% - 52px)); max-width:none; max-height:calc(100dvh - 48px);
  padding:0; border:0; border-radius:26px; background:var(--settings-main-solid,var(--theme-main-solid,#fff));
  color:var(--settings-main-text,var(--theme-main-text,#132643)); overflow:auto; overscroll-behavior:contain;
  box-shadow:0 20px 68px #081b3833;
}
dialog.sunrise-host:has(.is-pass) { width:min(458px,calc(100% - 36px)); }
dialog.sunrise-host::backdrop { background:#09182961; backdrop-filter:blur(5px); }
@media(max-width:749px),(max-height:490px) {
  dialog.sunrise-host,dialog.sunrise-host:has(.is-pass) {
    width:100%; height:100dvh; max-height:100dvh; border-radius:0;
    padding-block:var(--mobile-header-offset,env(safe-area-inset-top,0px)) max(var(--native-keyboard-inset,0px),var(--native-safe-area-bottom,env(safe-area-inset-bottom,0px)));
  }
}
</style>
<style scoped>
.diagnostic { width:100%; text-align:left; overflow-wrap:anywhere; font-size:12px; }
.diagnostic textarea { box-sizing:border-box; width:100%; color:inherit; background:transparent; font:inherit; border:1px solid var(--line); margin:6px 0; }
.sunrise {
  --paper:var(--settings-main-solid,var(--theme-main-solid,#fff));
  --ink:var(--settings-main-text,var(--theme-main-text,#132643));
  --muted:color-mix(in srgb,var(--ink) 70%,var(--paper));
  --soft:color-mix(in srgb,var(--paper) 92%,#508cf5);
  --line:color-mix(in srgb,var(--ink) 14%,transparent);
  --accent:#2459e7;
  --accent-ink:color-mix(in srgb,var(--ink) 30%,#4380ff);
  --pad:clamp(19px,7vw,32px);
  container:pairing / inline-size; box-sizing:border-box; display:flex; flex-direction:column;
  width:100%; min-height:100%; min-width:0; color:var(--ink); font:inherit; line-height:1.5;
  background:linear-gradient(180deg,color-mix(in srgb,var(--paper) 95%,#559dff),var(--paper) 58%);
  overflow-wrap:anywhere; isolation:isolate;
}
.sunrise :is(h2,h3,p,form,button,textarea,input,article,div,header) { margin:0; min-width:0; box-sizing:border-box; }
.sunrise :is(button,input,textarea) { padding:0; border:0; font:inherit; color:inherit; background:none; }
.sunrise :is(button,textarea,input):focus-visible { outline:2px solid #5786ff; outline-offset:3px; }
.sunrise button { display:inline-flex; align-items:center; justify-content:center; min-height:44px; gap:8px; cursor:pointer; touch-action:manipulation; }
.sunrise button:disabled { cursor:default; opacity:.62; }
.sunrise button:not(:disabled):active { transform:scale(.98); }
.sunrise picture { display:contents; }
.sunrise svg { flex-shrink:0; }
.sunrise header { display:grid; grid-template-columns:44px 1fr 44px; align-items:center; padding:10px clamp(11px,4vw,23px); }
.sunrise .round { width:44px; height:44px; border-radius:50%; }
.sunrise h2 { font-size:17px; font-weight:600; line-height:1.45; text-align:center; outline:none; }
.sunrise p { color:var(--muted); text-align:center; font-size:14px; line-height:1.65; text-wrap:pretty; }
.sunrise .help { padding:15px 20px 4px; margin:0 auto; width:min(90%,620px); border-radius:16px; background:var(--soft); text-align:center; }
.sunrise .help p + p { margin-top:5px; }
.sunrise .link { font-size:14px; color:var(--accent-ink); }
.sunrise .connect-layout { flex:1; display:flex; flex-direction:column; align-items:center; margin-inline:auto; width:min(100%,496px); padding:0 var(--pad) clamp(22px,5vh,46px); }
.sunrise .hero { flex:1; text-align:center; width:100%; display:flex; flex-direction:column; align-items:center; justify-content:center; padding:12px 0 clamp(22px,4.6vh,46px); }
.sunrise .hero img { display:block; height:auto; width:min(100%,40dvh,372px); }
.sunrise .hero h3 { font-size:clamp(23px,6.7vw,28px); font-weight:700; line-height:1.38; margin-top:clamp(12px,3.4vh,37px); }
.sunrise .hero p { margin-top:8px; font-size:clamp(13px,3.4vw,14px); }
.sunrise .actions { flex:.3 0 auto; display:flex; flex-direction:column; justify-content:center; width:100%; }
.sunrise :is(.action,.go) { background:var(--accent); color:white; border-radius:100px; font-size:16px; font-weight:600; }
.sunrise .action { min-height:54px; padding:9px 15px; width:100%; }
.sunrise .divider { display:flex; align-items:center; gap:14px; margin:clamp(20px,3.6vh,33px) 0 16px; color:var(--muted); font-size:13px; }
.sunrise .divider::before,.sunrise .divider::after { content:''; flex:1; background:var(--line); height:1px; }
.sunrise .entry { display:grid; grid-template-columns:minmax(0,1fr) 52px; gap:12px; align-items:center; }
.sunrise textarea { width:100%; height:64px; resize:none; padding:11px 14px; border-radius:16px; font-size:14px; line-height:21px; background:var(--soft); overflow-wrap:anywhere; word-break:break-all; }
.sunrise textarea::placeholder { color:var(--muted); line-height:40px; opacity:1; }
.sunrise .go { width:52px; height:52px; }
.sunrise .go:disabled { opacity:1; background:color-mix(in srgb,var(--paper) 86%,#578eea); color:var(--muted); }
.sunrise .manual label { display:block; margin-bottom:10px; font-size:15px; font-weight:600; }
.sunrise .manual .entry { grid-template-columns:minmax(0,1fr); gap:18px; }
.sunrise .manual textarea { height:106px; padding:15px; }
.sunrise .manual textarea::placeholder { line-height:21px; }
.sunrise .manual .go { width:100%; min-height:48px; }
.sunrise .feedback { min-height:36px; padding-top:8px; text-align:center; }
.sunrise [role=alert] { color:color-mix(in srgb,#f04b44 68%,var(--ink)); }
.sunrise .local { margin-top:clamp(14px,4vh,42px); padding:16px; width:100%; border-radius:21px; gap:13px; text-align:left; background:var(--soft); }
.sunrise .badge { display:grid; place-content:center; width:45px; height:45px; flex-shrink:0; border-radius:13px; background:var(--paper); color:var(--accent-ink); }
.sunrise .local strong,.sunrise .local small { display:block; }
.sunrise .local strong { font-size:16px; font-weight:600; }
.sunrise .local small { color:var(--muted); font-size:13px; margin-top:3px; }
.sunrise .local > svg { margin-left:auto; color:var(--muted); }
.sunrise .security { display:flex; align-items:center; justify-content:center; gap:6px; color:var(--muted); font-size:13px; }
.sunrise.is-pass { background:linear-gradient(150deg,var(--paper),var(--soft) 56%,var(--paper)); }
.sunrise .pass-layout { flex:1; display:flex; flex-direction:column; justify-content:center; align-items:center; gap:14px; width:min(100%,452px); margin-inline:auto; padding:10px var(--pad) 24px; }
.sunrise .pass { border-radius:24px; background:var(--paper); overflow:hidden; width:100%; text-align:center; box-shadow:0 12px 36px #1639631a; }
.sunrise .landscape { width:100%; height:clamp(75px,12dvh,120px); background:linear-gradient(120deg,var(--soft),color-mix(in srgb,var(--paper) 84%,#6b91cd)); }
.sunrise .landscape img { display:block; width:100%; height:100%; object-fit:cover; }
.sunrise .pass h3 { display:flex; align-items:center; justify-content:center; gap:8px; padding:18px 15px 10px; font-size:16px; line-height:1.45; font-weight:600; }
.sunrise .pass .qr { display:block; cursor:zoom-in; width:min(84%,clamp(205px,32.5dvh,292px)); margin:4px auto; aspect-ratio:1; background:white; padding:8px; border-radius:15px; }
.sunrise .pass.zoom .qr { width:94%; cursor:zoom-out; }
.sunrise .qr img { display:block; width:100%; height:100%; object-fit:contain; }
.sunrise .pass .instruction { padding:9px 12px 17px; font-size:13px; }
.sunrise .copyrow { display:grid; grid-template-columns:minmax(0,1fr) auto; gap:10px; padding:17px 18px; border-top:1.5px dashed var(--line); position:relative; }
.sunrise .copyrow::before,.sunrise .copyrow::after { content:''; position:absolute; top:-10px; width:20px; height:20px; border-radius:50%; background:var(--soft); }
.sunrise .copyrow::before{left:-10px}.sunrise .copyrow::after{right:-10px}
.sunrise .copyrow input { width:100%; appearance:none; font:500 15px/1.5 var(--font-mono,monospace); text-overflow:ellipsis; overflow:hidden; padding-inline:3px; }
.sunrise .copyrow input:focus { text-overflow:clip; }
.sunrise .copy { background:var(--soft); color:var(--accent-ink); border-radius:50px; padding:0 14px; font-size:14px; }
.sunrise :slotted(button) { min-height:42px; border:0; border-radius:30px; padding:6px 15px; color:var(--accent-ink); background:transparent; font:inherit; cursor:pointer; }
.sunrise :slotted(p) { margin:4px 14px 18px; color:var(--muted); font-size:14px; line-height:1.6; }
/* The QR has its own still surface. Only the illustration on the entry side animates. */
.sunrise .connect-layout.duplex {
  flex:1 0 auto; justify-content:center; gap:24px; padding-block:12px 28px;
}
.sunrise .duplex .pass { width:min(100%,378px); margin-inline:auto; }
.sunrise .duplex .pass h3 { padding:17px 10px 11px; font-size:17px; }
.sunrise .duplex .pass .instruction { padding:7px 12px 13px; }
.sunrise .duplex .pass .qr { width:min(80%,clamp(204px,31dvh,266px)); }
.sunrise .duplex .pass.zoom .qr { width:94%; }
.sunrise .duplex .copyrow { padding:12px 15px; border-top:1px solid var(--line); }
.sunrise .duplex .copyrow::before,.sunrise .duplex .copyrow::after { display:none; }
.sunrise .duplex .actions { flex:none; }
.sunrise .link-device { width:min(75%,250px); height:auto; display:block; margin:0 auto 12px; }
.sunrise .duplex .manual label { text-align:center; font-size:17px; margin-bottom:16px; }
.sunrise .duplex .feedback:not(:has(p,button)) { min-height:12px; }
@container pairing (min-width:680px) {
  .sunrise .connect-layout.duplex { grid-template-columns:1fr 1fr; gap:6%; padding:16px 6% 40px; min-height:0; }
}
@container pairing (max-width:679px) {
  .sunrise .duplex .actions { position:relative; }
  .sunrise .duplex .manual label { display:flex; align-items:center; text-align:start; min-height:48px; margin:0 96px 8px 2px; }
  .sunrise .link-device { position:absolute; top:-6px; right:4px; width:90px; margin:0; pointer-events:none; }
  .sunrise .duplex .manual .entry { gap:12px; }
  .sunrise .duplex .manual textarea { height:78px; }
  .sunrise .duplex .pass .qr { width:min(77%,clamp(186px,27dvh,238px)); }
  .sunrise .duplex .pass.zoom .qr { width:94%; }
}
@media(hover:hover){
 .sunrise :is(.action,.go):enabled:hover { background:#1849ca; }
 .sunrise .round:hover,.sunrise .local:hover,.sunrise .copy:hover { background:color-mix(in srgb,var(--paper) 84%,#578eea); }
}
@container pairing (min-width:680px){
 .sunrise .connect-layout { width:100%; display:grid; grid-template-columns:1.05fr 1fr; gap:6%; padding:40px 6% 62px; min-height:min(480px,76dvh); }
 .sunrise .hero { padding:0; }
 .sunrise .hero h3 { font-size:26px; margin-top:20px; }
 .sunrise .hero img { width:min(100%,52dvh); }
 .sunrise .local { margin-top:14px; }
}
@media(max-height:700px){
 .sunrise header { padding-block:5px; }
 .sunrise .hero img { width:min(92%,30dvh); }
 .sunrise .hero h3 { margin-top:10px; font-size:23px; }
 .sunrise .hero { padding-block:5px 18px; }
 .sunrise .landscape { height:64px; }
 .sunrise .local { margin-top:4px; padding:12px 14px; }
 .sunrise .pass-layout { padding-block:4px 12px; gap:8px; }
 .sunrise .copyrow { padding-block:12px; }
 .sunrise .connect-layout { padding-block:6px 18px; }
}
@media(max-width:430px) and (max-height:740px) {
 .sunrise .hero img { width:min(92%,28dvh); }
 .sunrise .hero h3 { margin-top:10px; font-size:23px; }
 .sunrise .hero { padding-block:5px 16px; }
 .sunrise .local { margin-top:4px; }
}
@media(max-width:430px) and (min-height:601px) and (max-height:740px) {
 .sunrise .landscape { height:60px; }
 .sunrise .pass-layout { gap:10px; }
}
@media(max-width:350px) and (max-height:600px) {
 .sunrise .landscape { height:40px; }
 .sunrise .pass h3 { padding-block:12px 6px; }
}
@media(min-width:640px) and (max-height:490px) {
 .sunrise .pass-layout { width:min(100%,670px); padding:0 16px 6px; gap:6px; }
 .sunrise .pass-layout .pass:has(.qr):not(.zoom) { display:grid; grid-template-columns:42% 58%; align-items:center; grid-template-rows:auto auto auto; padding:8px 14px; }
 .sunrise .pass-layout .pass:not(.zoom) .qr { grid-row:1 / 4; grid-column:1; width:min(100%,50dvh); margin-block:0; }
 .sunrise .pass-layout .pass:not(.zoom) .instruction { padding-block:6px 10px; }
 .sunrise .pass-layout .pass:not(.zoom) h3 { padding-block:6px 2px; }
 .sunrise .pass-layout .pass:not(.zoom) .copyrow::before,.sunrise .pass:not(.zoom) .copyrow::after { display:none; }
}
@media(max-height:500px) {
 .sunrise .hero img,.sunrise .landscape { display:none; }
 .sunrise .hero h3 { margin:0; font-size:20px; }
 .sunrise .connect-layout { min-height:0; }
 .sunrise .local { margin-top:0; }
 .sunrise .divider { margin-block:13px; }
 .sunrise .manual textarea { height:76px; }
}
</style>
