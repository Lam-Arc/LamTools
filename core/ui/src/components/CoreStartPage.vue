<template>
  <main
    class="core-start-page"
    :class="{ 'has-project': hasProject }"
    :data-state="hasProject ? 'project-no-session' : 'no-project'"
    data-core-start-page
  >
    <div class="core-start-page-content">
      <!-- user:“桌面端的通用 UI 也公式化过一遍”+(入口用目录图标和真正可操作的按钮说明下一步)。 -->
      <span class="core-start-page-icon"><FolderOpen :size="28" :stroke-width="1.65" aria-hidden="true" /></span>
      <h1>{{ hasProject ? t("从一个新会话开始") : t("先选一个工作目录") }}</h1>
      <p class="core-start-page-description">
        {{ hasProject
          ? t("当前项目还没有可用会话。新建会话后即可开始工作。")
          : t("项目保存工作目录、会话和运行配置。") }}
      </p>

      <div class="core-start-page-actions">
        <button
          v-if="hasProject"
          class="core-start-page-action primary"
          type="button"
          data-start-new-session
          @click="emit('new-session')"
        ><Plus :size="16" aria-hidden="true" />{{ t("新建会话") }}</button>
        <button
          v-else
          class="core-start-page-action primary"
          type="button"
          data-start-new-project
          @click="emit('new-project')"
        ><Plus :size="16" aria-hidden="true" />{{ t("新建项目") }}</button>
        <button
          v-if="hasProject"
          class="core-start-page-action secondary"
          type="button"
          data-start-select-project
          :title="t('选择已登记项目')"
          @click="emit('select-project')"
        >{{ t("选择项目") }}</button>
      </div>

      <section v-if="recentProjects.length" class="core-start-page-recent" aria-labelledby="core-start-page-recent-title">
        <h2 id="core-start-page-recent-title">{{ t("最近项目") }}</h2>
        <div class="core-start-page-recent-list">
          <button
            v-for="project in recentProjects"
            :key="project.id"
            class="core-start-page-recent-item"
            type="button"
            :title="project.workRoot"
            :aria-label="t('打开项目 {0}', { 0: project.name })"
            :data-recent-project="project.id"
            @click="emit('open-recent-project', project.id)"
          >
            <span class="core-start-page-recent-copy">
              <span class="core-start-page-recent-name">{{ project.name }}</span>
              <span class="core-start-page-recent-path">{{ project.workRoot }}</span>
            </span>
            <time class="core-start-page-recent-time" :datetime="project.openedAt">{{ formatOpenedAt(project.openedAt) }}</time>
          </button>
        </div>
      </section>
    </div>
  </main>
</template>

<script setup lang="ts">
import { t } from '@/i18n/index.ts'
import { FolderOpen, Plus } from 'lucide-vue-next'

export interface CoreRecentProject {
  id: string
  name: string
  workRoot: string
  openedAt: string
}

withDefaults(defineProps<{
  hasProject?: boolean
  recentProjects?: CoreRecentProject[]
}>(), {
  hasProject: false,
  recentProjects: () => [],
})

const emit = defineEmits<{
  'new-project': []
  'select-project': []
  'new-session': []
  'open-recent-project': [projectId: string]
}>()

function formatOpenedAt(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.valueOf())) return t("最近打开")
  const elapsed = Date.now() - date.valueOf()
  if (elapsed >= 0 && elapsed < 60_000) return t("刚刚打开")
  if (elapsed >= 0 && elapsed < 3_600_000) return t("{0} 分钟前", { 0: Math.max(1, Math.floor(elapsed / 60_000)) })
  if (elapsed >= 0 && elapsed < 86_400_000) return t("{0} 小时前", { 0: Math.floor(elapsed / 3_600_000) })
  if (elapsed >= 0 && elapsed < 7 * 86_400_000) return t("{0} 天前", { 0: Math.floor(elapsed / 86_400_000) })
  return new Intl.DateTimeFormat('zh-CN', { month: 'short', day: 'numeric' }).format(date)
}
</script>

<style scoped>
.core-start-page {
  --text: var(--theme-main-text);
  position: relative;
  isolation: isolate;
  display: grid;
  min-height: 100%;
  overflow: hidden;
  place-items: center;
  padding: var(--space-6);
  background: var(--theme-main-background);
  color: var(--text);
}

.core-start-page-content {
  width: min(100%, 430px);
  padding: var(--space-5);
}

.core-start-page-icon {
  display: grid;
  width: 56px;
  height: 56px;
  place-items: center;
  margin-bottom: var(--space-4);
  border: 1px solid var(--theme-main-border);
  border-radius: var(--radius-lg);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: var(--theme-main-soft-background);
}

.core-start-page h1 {
  margin: 0;
  font-size: 28px;
  font-weight: 740;
  letter-spacing: -0.025em;
  line-height: 1.2;
  text-wrap: balance;
}

.core-start-page-description {
  max-width: 38ch;
  margin: var(--space-3) 0 0;
  color: color-mix(in srgb, var(--text) 68%, transparent);
  font-size: 14px;
  line-height: 1.65;
}

.core-start-page-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-top: var(--space-5);
}

.core-start-page-action {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  min-height: 38px;
  border: 0;
  border-radius: var(--radius-sm);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  padding: 0 var(--space-3);
  font: inherit;
  font-size: 13px;
  font-weight: 650;
  cursor: pointer;
  transition: background var(--dur-fast) var(--ease-out), filter var(--dur-fast) var(--ease-out);
}

.core-start-page-action.primary {
  background: var(--theme-control-background);
  color: var(--theme-control-text);
}

.core-start-page-action.primary:hover { filter: brightness(.94); }
.core-start-page-action.primary:active { filter: brightness(.9); }

.core-start-page-action:disabled {
  cursor: default;
  opacity: .45;
}

.core-start-page-action.secondary {
  background: color-mix(in srgb, var(--text) var(--alpha-hover), transparent);
  color: var(--text);
}

.core-start-page-action.secondary:hover {
  background: color-mix(in srgb, var(--text) var(--alpha-active), transparent);
}

.core-start-page-action.secondary:active {
  background: color-mix(in srgb, var(--text) var(--alpha-press), transparent);
}

.core-start-page-action:focus-visible,
.core-start-page-recent-item:focus-visible {
  outline: 2px solid var(--blue);
  outline-offset: 2px;
}

.core-start-page-recent {
  margin-top: var(--space-6);
}

.core-start-page-recent h2 {
  margin: 0 0 var(--space-2);
  color: color-mix(in srgb, var(--text) 64%, transparent);
  font-size: 13px;
  font-weight: 680;
}

.core-start-page-recent-list {
  display: grid;
}

.core-start-page-recent-item {
  display: flex;
  min-width: 0;
  min-height: 54px;
  align-items: center;
  gap: var(--space-3);
  border: 0;
  border-radius: 0;
  padding: var(--space-2) var(--space-1);
  background: transparent;
  color: var(--text);
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.core-start-page-recent-item:hover,
.core-start-page-recent-item:active {
  background: linear-gradient(90deg, transparent, color-mix(in srgb, var(--text) var(--alpha-hover), transparent) var(--row-fade), color-mix(in srgb, var(--text) var(--alpha-hover), transparent) calc(100% - var(--row-fade)), transparent);
}

.core-start-page-recent-item:active {
  background: linear-gradient(90deg, transparent, color-mix(in srgb, var(--text) var(--alpha-active), transparent) var(--row-fade), color-mix(in srgb, var(--text) var(--alpha-active), transparent) calc(100% - var(--row-fade)), transparent);
}

.core-start-page-recent-copy {
  display: grid;
  min-width: 0;
  gap: 2px;
}

.core-start-page-recent-name,
.core-start-page-recent-path,
.core-start-page-recent-time {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.core-start-page-recent-name {
  font-size: 14px;
  font-weight: 630;
}

.core-start-page-recent-path {
  color: color-mix(in srgb, var(--text) 52%, transparent);
  font-family: var(--font-mono);
  font-size: 11px;
}

.core-start-page-recent-time {
  margin-left: auto;
  color: color-mix(in srgb, var(--text) 50%, transparent);
  font-size: 12px;
}

@media (max-width: 640px) {
  .core-start-page { padding: var(--space-4); }
  .core-start-page-content { padding: var(--space-4); }
  .core-start-page-recent-time { display: none; }
}

@media (prefers-reduced-motion: reduce) {
  .core-start-page-action { transition: none; }
}
</style>
