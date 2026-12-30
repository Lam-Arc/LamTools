<script setup lang="ts">
import { computed, ref, useId, watch } from 'vue'
import { Ellipsis, Monitor, MonitorSmartphone, Smartphone } from 'lucide-vue-next'
const props = defineProps<{
  name: string
  identity?: string
  status: string
  kind: 'computer' | 'mobile' | 'unknown'
  current?: boolean
  localLabel?: string
  available?: boolean
  wallpaper?: string
  moreLabel?: string
  expanded?: boolean
}>()
const emit = defineEmits<{ 'toggle-more': [] }>()
const moreId = useId()
const trigger = ref<HTMLButtonElement>()
function dismiss(event: KeyboardEvent) {
  if (!props.moreLabel || !props.expanded) return
  event.stopPropagation()
  emit('toggle-more')
  trigger.value?.focus()
}
const failedWallpaper = ref('')
const visibleWallpaper = computed(() => props.wallpaper && props.wallpaper !== failedWallpaper.value
  && /^data:image\/jpeg;base64,[A-Za-z0-9+/]+={0,2}$/.test(props.wallpaper) ? props.wallpaper : '')
watch(() => props.wallpaper, () => { failedWallpaper.value = '' })
function wallpaperFailed(event: Event) {
  const src = (event.currentTarget as HTMLImageElement).getAttribute('src')
  if (src === props.wallpaper) failedWallpaper.value = src || ''
}
</script>
<template>
  <!-- user:“本机主要功能是被连接，其他设备是访问/管理”+(主机独立视觉、访问设备紧凑排列，主操作均在壁纸下方)。 -->
  <article class="connection-device" data-device-card :data-device-local="localLabel ? '' : undefined"
    :class="{ 'is-current': current, 'is-local': localLabel, 'is-wallpaper': visibleWallpaper }" @keydown.esc="dismiss">
    <div class="connection-device__visual" :class="{ 'has-wallpaper': visibleWallpaper, 'has-visual-side': $slots.visualSide }" data-device-visual>
      <img v-if="visibleWallpaper" :key="visibleWallpaper" class="connection-device__wallpaper"
        :src="visibleWallpaper" alt="" aria-hidden="true" decoding="async" draggable="false" @error="wallpaperFailed" />
      <div class="connection-device__identity">
        <span class="connection-device__icon">
          <Monitor v-if="kind === 'computer'" :size="localLabel ? 17 : 23" :stroke-width="1.7" aria-hidden="true" />
          <Smartphone v-else-if="kind === 'mobile'" :size="localLabel ? 17 : 23" :stroke-width="1.7" aria-hidden="true" />
          <MonitorSmartphone v-else :size="23" :stroke-width="1.7" aria-hidden="true" />
          {{ localLabel }}
        </span>
        <div class="connection-device__labels">
          <h3 :title="name">{{ name }}</h3>
          <p><span v-if="available" class="connection-device__light" aria-hidden="true"></span>{{ status }}<span v-if="identity" class="connection-device__id"> · {{ identity }}</span></p>
        </div>
      </div>
      <div v-if="$slots.visualSide" class="connection-device__visual-side"><slot name="visualSide" /></div>
    </div>
    <div v-if="$slots.actions || moreLabel" class="connection-device__actions" role="group" :aria-label="identity ? name + ' · ' + identity : name">
      <slot name="actions" />
      <button v-if="moreLabel" ref="trigger" type="button" class="device-pill device-pill--more" :aria-label="moreLabel"
        :aria-expanded="expanded" :aria-controls="expanded ? moreId : undefined" @click="emit('toggle-more')">
        <Ellipsis :size="19" aria-hidden="true" />
      </button>
    </div>
    <div v-if="$slots.belowActions" class="connection-device__below-actions"><slot name="belowActions" /></div>
    <div v-if="$slots.more && (!moreLabel || expanded)" :id="moreId" class="connection-device__more"><slot name="more" /></div>
  </article>
</template>

<style>
/* The list parents differ on Android and desktop. Keep their section geometry shared. */
[data-remote-connection] .device-cards {
  --device-ink:var(--settings-main-text,var(--theme-main-text,#18243b));
  --device-paper:var(--settings-main-solid,var(--theme-main-solid,#fff));
  --device-action:color-mix(in srgb,var(--device-ink) 7%,var(--device-paper));
  --device-accent:#275de9;
  container:connection-list / inline-size;
  display:grid;
  grid-template-columns:minmax(0,1fr);
  gap:12px;
  min-width:0;
  color:var(--device-ink);
}
[data-remote-connection] .device-cards__others { margin-top:10px; min-width:0; }
[data-remote-connection] .device-cards__toolbar {
  display:flex; gap:12px; align-items:center; justify-content:space-between; margin-bottom:12px;
}
[data-remote-connection] .device-cards__toolbar h3 {
  display:flex; align-items:baseline; gap:9px; min-width:0; margin:0;
  color:var(--device-ink); font-size:17px; font-weight:600; line-height:1.4; overflow-wrap:anywhere;
}
[data-remote-connection] .device-cards__toolbar h3 span {
  font-size:14px; font-weight:400; color:color-mix(in srgb,currentColor 64%,transparent);
}
[data-remote-connection] .device-cards__toolbar button.home-add-trigger {
  display:inline-flex; align-items:center; justify-content:center; gap:6px; min-height:42px;
  padding:6px 15px; border:0; border-radius:25px; corner-shape: var(--sunday-g2-corner, superellipse(2)); font:inherit; font-size:13px; font-weight:500;
  color:var(--device-ink); background:var(--device-action); cursor:pointer;
}
[data-remote-connection] .device-cards__peers {
  display:grid; grid-template-columns:minmax(0,1fr); min-width:0;
  border-radius:20px;
  corner-shape: var(--sunday-g2-corner, superellipse(2)); overflow:hidden;
}
[data-remote-connection] .device-cards__empty {
  text-align:center; font-size:14px; margin:0; padding:30px 12px;
  color:color-mix(in srgb,var(--device-ink) 70%,transparent);
}
@container connection-list (max-width:440px) {
  [data-remote-connection] .device-cards__others { margin-top:4px; }
}
</style>

<style scoped>
.connection-device {
  --surface:color-mix(in srgb,var(--device-ink,var(--theme-main-text)) 4%,var(--device-paper,var(--theme-main-solid)));
  --pill:color-mix(in srgb,var(--device-ink,var(--theme-main-text)) 7%,var(--surface));
  --quiet:color-mix(in srgb,currentColor 75%,transparent);
  --theme-raised-face:var(--pill);
  min-width:0; box-sizing:border-box; border:1px solid transparent; border-radius:20px; corner-shape: var(--sunday-g2-corner, superellipse(2));
  background:var(--surface); color:var(--device-ink,var(--theme-main-text));
  container:device / inline-size;
}
.connection-device.is-local { border-radius:24px; corner-shape: var(--sunday-g2-corner, superellipse(2)); }
.connection-device__visual {
  display:flex; align-items:center; min-height:86px; position:relative; isolation:isolate;
  overflow:hidden; padding:18px; box-sizing:border-box; border-radius:19px 19px 0 0; corner-shape: var(--sunday-g2-corner, superellipse(2));
}
.is-local .connection-device__visual {
  min-height:136px; padding:22px 25px; border-radius:23px 23px 0 0; corner-shape: var(--sunday-g2-corner, superellipse(2));
  background:linear-gradient(115deg,color-mix(in srgb,#638dff 14%,var(--surface)),color-mix(in srgb,#88baff 6%,var(--surface)));
}
.is-local .connection-device__visual:only-child { border-radius:23px; corner-shape: var(--sunday-g2-corner, superellipse(2)); }
.is-local .connection-device__visual.has-visual-side {
  display:grid; grid-template-columns:minmax(0,1fr) auto; gap:10px 18px; align-items:center;
}
.connection-device__visual-side { min-width:0; max-width:100%; justify-self:end; align-self:end; }
@container device (max-width:490px) {
  .is-local .connection-device__visual.has-visual-side { grid-template-columns:minmax(0,1fr); }
}
@container device (max-width:286px) {
  .is-local .connection-device__visual.has-visual-side { padding-inline:10px; }
}
.connection-device__wallpaper {
  position:absolute; inset:-6px; width:calc(100% + 12px); height:calc(100% + 12px);
  z-index:-2; object-fit:cover; filter:blur(3px); pointer-events:none;
}
.connection-device__visual.has-wallpaper { color:white; }
.connection-device__visual.has-wallpaper::after {
  content:''; position:absolute; z-index:-1; inset:0;
  background:linear-gradient(102deg,rgba(6,14,33,.76),rgba(9,16,35,.58) 57%,rgba(13,21,43,.28));
}
.connection-device__identity { display:flex; width:100%; min-width:0; align-items:center; gap:13px; }
.connection-device__icon {
  flex:none; display:inline-flex; align-items:center; justify-content:center; width:45px; height:45px;
  border-radius:14px;
  corner-shape: var(--sunday-g2-corner, superellipse(2)); background:color-mix(in srgb,currentColor 7%,transparent);
}
.connection-device__labels { min-width:0; max-width:100%; }
.connection-device h3 {
  margin:0; font-size:16px; font-weight:600; line-height:1.4; color:inherit;
  overflow:hidden; white-space:nowrap; text-overflow:ellipsis;
}
.connection-device p {
  margin:4px 0 0; font-size:13px; line-height:1.5; overflow-wrap:anywhere; color:var(--quiet);
}
.has-wallpaper p { color:rgba(255,255,255,.96); }
.has-wallpaper .connection-device__identity { text-shadow:0 1px 3px rgba(0,0,0,.42); }
@container device (max-width:500px) {
  .connection-device__visual.has-wallpaper::after {
    background:linear-gradient(100deg,rgba(6,14,33,.73),rgba(9,16,35,.58) 64%,rgba(9,16,35,.26));
  }
}
.has-wallpaper .connection-device__icon { background:rgba(245,248,255,.14); }
.connection-device__light {
  display:inline-block; width:7px; height:7px; margin-inline-end:7px;
  border-radius:50%;
  corner-shape: round; vertical-align:2px; background:#20b584;
}
.has-wallpaper .connection-device__light { background:#61e8b7; }
.connection-device__id { font:12px/1.5 var(--font-mono,monospace); }
.is-local .connection-device__identity { flex-direction:column; align-items:flex-start; gap:14px; }
.is-local .connection-device__icon {
  display:inline-flex; width:auto; height:auto; gap:7px; background:none; font-size:13px; font-weight:500;
}
.is-local h3 { font-size:clamp(20px,3.6cqi,25px); line-height:1.3; letter-spacing:-.01em; }
.is-local p { margin-top:6px; }
.connection-device__actions { display:flex; align-items:center; gap:8px; padding:0 14px 14px; }
.connection-device__actions :deep(.device-pill) { flex:1 1 0; }
.connection-device__actions .device-pill--more { flex:0 0 46px; }
.connection-device__actions :deep(.device-pill), .connection-device__more :deep(.device-pill) {
  box-sizing:border-box; display:inline-flex; gap:7px; align-items:center; justify-content:center;
  padding:5px 12px; min-width:44px; min-height:44px; cursor:pointer;
  border:0; border-radius:999px; corner-shape: round; background:var(--pill); color:inherit;
  font:inherit; line-height:1.4; font-size:13px; font-weight:500; white-space:normal; overflow-wrap:anywhere;
}
.connection-device :deep(.device-pill svg) { flex:none; }
.connection-device__actions .device-pill--more[aria-expanded=true] { background:color-mix(in srgb,currentColor 14%,var(--surface)); }
.is-local .connection-device__actions, .has-wallpaper + .connection-device__actions { padding-top:14px; }
.is-local .connection-device__actions { padding-inline:18px; gap:10px; }
.is-local .connection-device__actions :deep(.device-pill) { flex:0 1 auto; padding-inline:19px; font-size:14px; }
.is-local .connection-device__actions .device-pill--more { margin-inline-start:auto; flex:0 0 50px; padding-inline:8px; }
.connection-device.is-local .connection-device__actions :deep(.device-pill--primary:enabled) {
  --theme-raised-face:var(--device-accent,#275de9);
  background:var(--theme-raised-face); color:#fff;
}
.connection-device__below-actions { margin:0 18px; }
.connection-device__below-actions:empty { display:none; }
@container device (max-width:390px){ .connection-device__below-actions { margin-inline:12px; } }
.connection-device__more { margin:0 14px; padding:12px 0; border-top:1px solid color-mix(in srgb,currentColor 9%,transparent); }
.connection-device__more :deep(.device-pill--danger) { color:color-mix(in srgb,#ed5658 73%,var(--device-ink)); }
.connection-device :deep(.device-pill:disabled) { opacity:.54; cursor:default; }
.connection-device :deep(.device-pill:focus-visible) { outline:2px solid #5786ff; outline-offset:2px; }
@media(hover:hover){
  .connection-device :deep(.device-pill:enabled:hover) { background:color-mix(in srgb,currentColor 12%,var(--surface)); }
  .connection-device.is-local .connection-device__actions :deep(.device-pill--primary:enabled:hover) { background:#164cd1; --theme-raised-face:#164cd1; }
}
@container device (max-width:390px){
  .connection-device__visual { padding:14px; min-height:80px; }
  .is-local .connection-device__visual { padding:18px; min-height:126px; }
  .connection-device__actions,.is-local .connection-device__actions { padding-inline:12px; padding-bottom:12px; gap:6px; }
  .is-local .connection-device__actions { padding-top:12px; }
  .connection-device__actions :deep(.device-pill),.is-local .connection-device__actions :deep(.device-pill) { flex:1 1 0; padding-inline:6px; gap:5px; font-size:13px; }
  .connection-device__actions .device-pill--more,.is-local .connection-device__actions .device-pill--more { flex:0 0 44px; }
}
@container device (max-width:299px) {
  .connection-device__actions :deep(.device-pill:not(.device-pill--more) svg) { display:none; }
  .connection-device__actions :deep(.device-pill),.is-local .connection-device__actions :deep(.device-pill) { font-size:12px; }
}
/* Peer actions align down the right edge. With less space, or an actual
   peer wallpaper, give them their own row instead of painting on the image. */
.device-cards__peers .connection-device {
  border:0; border-radius:0;
}
.device-cards__peers .connection-device + .connection-device {
  border-top:1px solid color-mix(in srgb,currentColor 6%,transparent);
}
.device-cards__peers .connection-device__visual {
  padding:10px 11px 8px; min-height:68px; border-radius:0;
}
.device-cards__peers .connection-device__visual.has-wallpaper { min-height:86px; padding:14px; }
.device-cards__peers .connection-device__identity { gap:8px; }
.device-cards__peers .connection-device__labels p { margin-top:2px; }
.device-cards__peers .connection-device__icon { background:transparent; }
.device-cards__peers .connection-device__icon svg { width:27px; height:27px; }
.device-cards__peers .connection-device__actions :deep(.device-pill) { min-height:42px; }
@container connection-list (min-width:580px) {
  .device-cards__peers .connection-device:not(.is-wallpaper) {
    display:grid; grid-template-columns:minmax(0,1fr) auto;
    align-items:center;
  }
  .device-cards__peers .connection-device__visual:not(.has-wallpaper) {
    padding:11px 8px 11px 16px; min-height:76px;
  }
  .device-cards__peers .connection-device__visual:not(.has-wallpaper) + .connection-device__actions {
    padding:0 14px 0 0;
  }
  .device-cards__peers .connection-device__actions :deep(.device-pill) { flex:none; padding:6px 16px; }
  .device-cards__peers .connection-device__actions .device-pill--more { padding:4px 13px; }
  .device-cards__peers .connection-device__more { grid-column:1/-1; margin:0 16px; }
}
@media(forced-colors:active){
  .connection-device,.connection-device :deep(.device-pill) { border:1px solid ButtonText; }
}
</style>
