<template>
  <label><input v-model="empty" type="checkbox"> 无项目</label>
  <!-- user:“pad 的 sunday M 是不是 UI 不正常，该修修该适配适配”+(在同一展项查看手机和 Pad 的宽度，不复制组件)。 -->
  <label><input v-model="tablet" type="checkbox"> 平板宽度</label>
  <div class="mobile-shell-preview" :class="{ 'mobile-shell-preview--tablet': tablet }">
    <MobileChatList
      v-if="active === 'chat'"
      :groups="empty ? [] : projects"
      :active-session-id="selectedSession"
      active-project-id="planning"
      @open="selectedSession = $event"
      @create="createSession('planning')"
      @create-session="createSession"
      @create-project="empty = false"
      @pick-environment="showEnvironment = true"
    >
      <template #tools>
        <MobileTopBar embedded remote-desktop-available @open-account="selection = '账号'" @open-search="selection = '全局搜索'" @open-diagnostics="selection = '诊断日志'" @open-remote-desktop="selection = '远程桌面'" />
      </template>
    </MobileChatList>
    <h3 v-else>{{ pageNames[active] }}</h3>
    <MobileContextPicker :open="showEnvironment" @close="showEnvironment = false" @connect="active = 'settings'; showEnvironment = false" />
    <MobileBottomNav :active="active" @select="active = $event" />
  </div>
  <p v-if="selection" role="status">{{ selection }}</p>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import MobileBottomNav, { type MobileNavKey } from '@/components/MobileBottomNav.vue'
import MobileChatList from '@/components/MobileChatList.vue'
import MobileContextPicker from '@/components/MobileContextPicker.vue'
import MobileTopBar from '@/components/MobileTopBar.vue'

// user:“你来做 UI 吧，以易用/美观为第一性，深度重做”+(展厅用真实控件预览手机首页和非空列表)。
const active = ref<MobileNavKey>('chat')
const pageNames = { workspace: '工作区', task: '任务', settings: '设置' }
const empty = ref(false)
const tablet = ref(false)
const showEnvironment = ref(false)
const selectedSession = ref('')
const selection = ref('')
const projects = ref([
  { id: 'planning', name: '周末计划', colorKey: 'blue', sessions: [{ id: 'sample', title: '整理周末会做的事' }] },
])

function createSession(projectId: string) {
  const project = projects.value.find(item => item.id === projectId)
  if (!project) return
  const id = String(project.sessions.length)
  project.sessions.unshift({ id, title: '新会话' })
  selectedSession.value = id
}
</script>

<style scoped>
.mobile-shell-preview {
  position: relative;
  width: min(100%, 390px);
  height: 570px;
  overflow: hidden;
  isolation: isolate;
  border: 1px solid var(--theme-main-border);
  border-radius: var(--radius-lg);
  background: var(--theme-main-background);
  color: var(--theme-main-text);
}

.mobile-shell-preview--tablet { width: min(100%, 1120px); }
.mobile-shell-preview h3 { margin: var(--space-4); }
.mobile-shell-preview :deep(:is(.mobile-chat-list, .mobile-bottom-nav, .mobile-context)) { position: absolute; }
.mobile-shell-preview__remote { position: absolute; inset: 0; z-index: var(--z-modal); }
</style>
