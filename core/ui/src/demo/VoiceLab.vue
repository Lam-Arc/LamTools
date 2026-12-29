<script setup lang="ts">
import { provide, ref } from 'vue'
import SpeechRecognitionSettings from '@/components/settings/SpeechRecognitionSettings.vue'
import SpeechSynthesisSettings from '@/components/settings/SpeechSynthesisSettings.vue'
import { errorFeedbackKey } from '@/helpers/errorFeedback'
import { speechFixture } from './voice-lab-state'
const section = ref<'stt'|'tts'>('stt'), feedback=ref('')
provide(errorFeedbackKey, (draft: string) => { feedback.value = draft })
</script>
<template>
  <div class="voice-lab" data-voice-lab>
    <header class="lab-head">
      <a href="./coverage.html">‹ 体验目录</a>
      <div><strong>语音设置</strong><small>桌面界面模拟 · 不访问设备 · 不生成真实音频或文件</small></div>
      <button data-voice-fail @click="speechFixture.failNext()">下次操作失败</button>
    </header>
    <nav aria-label="语音设置"><button data-voice-stt :aria-pressed="section==='stt'" @click="section='stt'">语音识别</button><button data-voice-tts :aria-pressed="section==='tts'" @click="section='tts'">朗读与音色</button></nav>
    <main><SpeechRecognitionSettings v-if="section==='stt'"/><SpeechSynthesisSettings v-else/></main>
    <section v-if="feedback"><p>反馈草稿（未发送）</p><pre>{{feedback}}</pre></section>
  </div>
</template>
<style scoped>
.voice-lab{min-height:100dvh;box-sizing:border-box;padding:16px 16px 48px;color:var(--theme-main-text);background:var(--theme-main-solid)}
.lab-head,nav,main,.voice-lab>section{width:min(100%,880px);margin-inline:auto}
.lab-head{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.lab-head>div{text-align:center;flex:1;min-width:160px}.lab-head small{display:block;opacity:.72;font-size:12px}
.lab-head a,.lab-head button,nav button{font:inherit;font-size:13px;border:1px solid color-mix(in srgb,currentColor 18%,transparent);border-radius:14px;corner-shape:superellipse(2);padding:9px 12px;color:inherit;background:none;cursor:pointer;text-decoration:none}
nav{display:flex;justify-content:center;gap:8px;margin-block:20px}nav button[aria-pressed=true]{background:var(--theme-main-text);color:var(--theme-main-solid)}
main{min-width:0}.voice-lab pre{white-space:pre-wrap;overflow-wrap:anywhere}
@media(max-width:600px){.voice-lab{padding:12px 12px 32px}.lab-head>div{order:3;flex-basis:100%}}
</style>
