<template>
  <div class="memory-view library-surface full-area-view" :class="{ 'library-workspace-page': !isMobile }" :aria-busy="loading">
    <!-- user:“遵从美观易用的第一性，重做”+(在同一行显示当前位置与当前操作，写作入口贴着记忆列表)。 -->
    <header :class="{ 'library-workspace-header': !isMobile }">
      <div class="library-mobile-head">
        <button v-if="!atProjectLevel || isMobile" class="library-back" type="button" :aria-label="t('返回')" :title="t('返回')" @click="onBackClick">
          <ArrowLeft :size="16" :stroke-width="1.8" aria-hidden="true" />
        </button>
        <p v-if="mode !== 'listing' && selected" class="library-crumb" data-memory-crumb>
          {{ rootLabel }}<template v-if="activeProject"><span class="crumb-sep" aria-hidden="true">›</span>{{ activeProject.name }}</template><template v-else-if="scope === 'global'"><span class="crumb-sep" aria-hidden="true">›</span>{{ t("全局记忆") }}</template><template v-if="isMobile"><span class="crumb-sep" aria-hidden="true">›</span>{{ truncateTitle(selectedName) }}</template>
        </p>
        <nav v-else-if="insideProject" class="library-crumb" data-memory-crumb :aria-label="t('位置')">
          <button type="button" class="crumb-link" @click="exitProject">{{ rootLabel }}</button>
          <span class="crumb-sep" aria-hidden="true">›</span>
          <button
            type="button"
            class="crumb-link"
            :class="{ 'crumb-link--current': !openFolder }"
            data-memory-crumb-project
            @click="goToFolder('')"
          >{{ activeProjectName }}</button>
          <template v-for="(step, index) in folderTrail" :key="step.dir">
            <span class="crumb-sep" aria-hidden="true">›</span>
            <button
              type="button"
              class="crumb-link"
              :class="{ 'crumb-link--current': index === folderTrail.length - 1 }"
              :data-memory-crumb-step="step.dir"
              @click="goToFolder(step.dir)"
            >{{ step.name }}</button>
          </template>
        </nav>
        <nav v-else-if="scope === 'global'" class="library-crumb" data-memory-crumb :aria-label="t('位置')">
          <button type="button" class="crumb-link" @click="leaveLocation">{{ t('记忆') }}</button>
          <span class="crumb-sep" aria-hidden="true">›</span>
          <button v-if="openFolder" type="button" class="crumb-link" @click="goToFolder('')">{{ t('全局记忆') }}</button>
          <span v-else class="crumb-link--current" aria-current="page">{{ t('全局记忆') }}</span>
          <template v-for="(step, index) in folderTrail" :key="step.dir">
            <span class="crumb-sep" aria-hidden="true">›</span>
            <button
              type="button"
              class="crumb-link"
              :class="{ 'crumb-link--current': index === folderTrail.length - 1 }"
              :data-memory-crumb-step="step.dir"
              @click="goToFolder(step.dir)"
            >{{ step.name }}</button>
          </template>
        </nav>
        <div v-else class="library-head-copy">
          <h1 v-if="isMobile" class="library-title" data-section-heading>{{ t("记忆") }}</h1>
          <h2 v-if="!isMobile" class="library-workspace-context">{{ t('记忆位置') }}</h2>
          <p v-else class="library-subtitle">{{ tierSubtitle }}</p>
        </div>
      </div>
      <FullAreaActions :to-band="isMobile && bandActions">
        <!-- 编辑：写完为止，只留保存 / 取消 -->
        <template v-if="mode === 'editor' && selected">
          <button class="library-button" type="button" data-memory-editor-cancel @click="requestCloseEditor">{{ t("取消") }}</button>
          <button
            class="library-button library-button--primary"
            type="button"
            :disabled="saving || !dirty"
            data-memory-editor-save
            @click="saveEditor"
          >{{ saving ? t("保存中…") : t("保存") }}</button>
        </template>
        <template v-else-if="mode === 'reader' && selected">
          <button class="library-button" type="button" data-memory-edit @click="openEditor(selected)">{{ t("编辑") }}</button>
          <!-- user:“清空指定作用域的核心认知”+(核心认知不是一个可删除的普通文件：清空后版本历史仍在)。 -->
          <button
            v-if="isCoreSelected"
            class="library-button library-button--danger"
            type="button"
            data-memory-core-clear
            @click="pendingClear = true"
          >{{ t("清空") }}</button>
          <button
            v-else
            class="library-button library-button--danger"
            type="button"
            data-memory-delete
            :disabled="deleting"
            @click="removeSelected"
          >{{ t("删除") }}</button>
        </template>
        <template v-else>
          <button class="icon-button" type="button" :disabled="loading" :aria-label="t('刷新')" :title="t('刷新')" data-memory-refresh @click="reload">
            <RefreshCw :size="14" :stroke-width="1.8" aria-hidden="true" />
          </button>
          <button v-if="canWrite || isMobile" class="library-button" type="button" :disabled="!canWrite" data-memory-create-folder @click="openDialog('create-folder')">{{ t("新建文件夹") }}</button>
          <button v-if="canWrite || isMobile" class="library-button library-button--primary" type="button" :disabled="!canWrite" data-memory-create-file @click="openDialog('create-file')">
            <Plus :size="14" :stroke-width="1.8" aria-hidden="true" />{{ t("新建记忆") }}</button>
        </template>
      </FullAreaActions>
    </header>

    <!-- ── 阅读子页 ── -->
    <section v-if="mode === 'reader' && selected" class="library-reader" :aria-label="t('记忆阅读')" data-memory-reader>
      <header class="library-reader-head">
        <h2 class="library-reader-title">{{ selectedName }}</h2>
        <p v-if="selected.dir || selected.modified" class="library-reader-meta">
          <span v-if="selected.dir">{{ selected.dir }}</span>
          <span v-if="selected.modified">{{ selected.modified }}</span>
        </p>
      </header>
      <!-- user:“查看最近一次自动整理时间 / 恢复”+(核心认知自带整理状态与可恢复版本)。 -->
      <div v-if="isCoreSelected" class="memory-core-panel" data-memory-core-panel>
        <p class="memory-core-meta">
          <span v-if="coreDream?.last_dream_at">{{ t("上次自动整理：{0}", { 0: formatStamp(coreDream.last_dream_at) }) }}</span>
          <span v-else>{{ t("还没有自动整理记录") }}</span>
          <span v-if="coreDream?.enabled === false">· {{ t("主动记忆已关闭") }}</span>
        </p>
        <p v-if="coreDream?.last_error" class="full-area-note full-area-note--error" role="alert"><SundayStatusMark kind="error" :size="18" /> {{ coreDream.last_error }}</p>
        <p v-if="coreNotice" class="full-area-note" role="status" data-memory-core-notice><SundayStatusMark kind="notice" :size="18" /> {{ coreNotice }}</p>
        <details v-if="coreVersions.length" class="memory-core-history" data-memory-core-versions>
          <summary>{{ t("历史版本") }} · {{ coreVersions.length }}</summary>
          <div class="memory-core-versions">
          <button
            v-for="version in coreVersions.slice(0, 6)"
            :key="version.id"
            class="library-button"
            type="button"
            :data-memory-core-version="version.id"
            @click="pendingRestore = version"
          >{{ version.modified }}</button>
          </div>
        </details>
      </div>
      <p v-if="contentLoading" class="full-area-note" role="status"><SundayStatusMark kind="loading" :size="18" /> {{ t("正在打开…") }}</p>
      <p v-else-if="contentError" class="full-area-note full-area-note--error" role="alert"><SundayStatusMark kind="error" :size="18" /> {{ contentError }}</p>
      <template v-else>
        <!-- user:“记忆重视联结/易读摘要”+(长记忆先给摘要，关联只导向当前记忆库内的条目)。 -->
        <div v-if="readingSummary" class="memory-reading-summary" data-memory-reading-summary>
          <strong>{{ t('摘要') }}</strong><p>{{ readingSummary }}</p>
        </div>
        <div v-if="outgoingMemories.length || incomingMemories.length" class="memory-connections">
          <button class="library-button" type="button" :aria-expanded="connectionsOpen" @click="connectionsOpen = !connectionsOpen">
            <Link2 :size="15" aria-hidden="true" />{{ t('关联记忆') }}
          </button>
          <div v-if="connectionsOpen && outgoingMemories.length" class="memory-connection-group">
            <h3>{{ t('链接到') }}</h3>
            <button v-for="link in outgoingMemories" :key="link.item.path" type="button" class="library-button"
              :title="link.item.path" :data-memory-link="link.item.path" @click="openEntry(link.item)">{{ link.label }}</button>
          </div>
          <div v-if="connectionsOpen && incomingMemories.length" class="memory-connection-group">
            <h3>{{ t('反向链接') }}</h3>
            <button v-for="item in incomingMemories" :key="item.path" type="button" class="library-button"
              :title="item.path" :data-memory-backlink="item.path" @click="openEntry(item)">{{ item.name }}</button>
          </div>
        </div>
        <article v-if="isMarkdownMemory" class="library-document" :class="{ 'memory-repeated-title': repeatedMemoryTitle }">
          <MarkdownRenderer :content="content" :file-references="false" wikilinks @click.capture="openInlineMemory" />
        </article>
        <pre v-else class="library-document memory-plain" data-memory-plain>{{ content }}</pre>
      </template>
    </section>

    <!-- ── 编辑子页：和资料库同一个编辑器 ── -->
    <section v-else-if="mode === 'editor' && selected" class="library-editor" :aria-label="t('记忆编辑')" data-memory-editor>
      <header class="library-editor-head">
        <h2 class="library-editor-title">{{ selectedName }}</h2>
        <p class="library-editor-meta">
          <span :class="dirty ? 'library-editor-state library-editor-state--dirty' : 'library-editor-state'" data-memory-editor-state>
            {{ dirty ? t("未保存") : t("已保存") }}
          </span>
          <span class="library-editor-path">{{ selected.path }}</span>
        </p>
      </header>
      <p v-if="editorLoading" class="full-area-note" role="status"><SundayStatusMark kind="loading" :size="18" /> {{ t("正在打开…") }}</p>
      <template v-else>
        <DocumentEditor ref="editorInput" id-prefix="memory-editor" :title="selectedName" v-model="draft">
          <template #preview="{ content }">
            <MarkdownRenderer v-if="selected?.path.toLowerCase().endsWith('.md')" :content="content" />
            <pre v-else class="memory-plain">{{ content }}</pre>
          </template>
        </DocumentEditor>
        <p v-if="saveError" class="full-area-note full-area-note--error" role="alert"><SundayStatusMark kind="error" :size="18" /> {{ saveError }}</p>
      </template>
    </section>

    <template v-else>
      <!-- ── 工具栏：搜索 + 视图切换 ── -->
      <div class="library-toolbar" data-memory-toolbar>
        <!-- user:“统一与去重：建立统一的 Design Tokens 和可复用组件体系”+(共享搜索框并保留本页查询和无障碍标签)。 -->
        <LibrarySearchField v-model="query" :label="atProjectLevel ? t('搜索位置') : t('搜索记忆')" :input-attrs="{ 'data-memory-search': '' }" />
        <!-- user:“统一与去重：建立统一的 Design Tokens 和可复用组件体系”+(共享视图切换并保留本页的状态与保存方式)。 -->
        <LibraryViewToggle v-if="!atProjectLevel" v-model="viewMode" data-memory-view-toggle />
      </div>

      <!-- 手机没有 memory RPC：如实说明，不做半截界面。 -->
      <p v-if="viewNote" class="full-area-note" data-memory-note>{{ viewNote }}</p>

      <!-- ── 项目档第一层：先选是哪个项目 ── -->
      <template v-else-if="atProjectLevel">
        <!-- user:“库本身的全局与项目划分也仅是一个文件划分”+(位置清单：全局 + 各项目；
             全局不依赖项目清单，项目读失败也挡不住它)。 -->
        <div class="library-locations" :aria-label="t('记忆位置')" data-memory-projects>
          <button
            class="library-location library-location--global"
            type="button"
            :aria-label="t('打开全局记忆')"
            data-memory-global
            @click="enterGlobal"
          >
            <span class="folder-card-icon" aria-hidden="true"><BookOpen :size="18" :stroke-width="1.6" /></span>
            <span class="folder-card-name">{{ t("全局记忆") }}</span>
            <ChevronRight :size="16" aria-hidden="true" />
          </button>
          <template v-if="!projectsLoading && !projectsError">
            <button
              v-for="project in filteredProjects"
              :key="project.id"
              class="library-location"
              type="button"
              :aria-label="t('打开 {0} 的项目记忆', { 0: project.name })"
              :data-memory-project="project.id"
              @click="enterProject(project)"
            >
              <span class="folder-card-icon" aria-hidden="true">
                <Folder :size="16" aria-hidden="true" />
              </span>
              <span class="folder-card-name">{{ project.name }}</span>
              <ChevronRight :size="16" aria-hidden="true" />
            </button>
          </template>
        </div>
        <p v-if="projectsLoading && !projects.length" class="full-area-note" role="status"><SundayStatusMark kind="loading" :size="18" /> {{ t("正在读取项目…") }}</p>
        <p v-else-if="projectsError" class="full-area-note full-area-note--error" role="alert" data-memory-project-error><SundayStatusMark kind="error" :size="18" />
          {{ projectsError }}<button class="library-link" type="button" @click="reload">{{ t("重试") }}</button>
        </p>
        <p v-else-if="!filteredProjects.length" class="full-area-note tab-empty" data-memory-no-projects>
          {{ projectsEmptyTitle }} — {{ projectsEmptyHint }}
        </p>
      </template>

      <template v-else>
        <p v-if="loading && !entries.length" class="full-area-note" role="status"><SundayStatusMark kind="loading" :size="18" /> {{ t("正在读取记忆…") }}</p>
        <p v-else-if="error" class="full-area-note full-area-note--error" role="alert"><SundayStatusMark kind="error" :size="18" />
          {{ error }}<button class="library-link" type="button" @click="reload">{{ t("重试") }}</button>
        </p>
        <template v-else>
        <!-- user:“查看当前 memory.md / 查看全局与项目记忆”+(核心认知固定在这一层，
             不混进普通条目；它自己就是会被自动注入的那份认知)。 -->
        <article v-if="!openFolder && !searching" class="memory-core-card" data-memory-core-card>
          <div class="memory-core-head">
            <Brain :size="16" :stroke-width="1.8" aria-hidden="true" />
            <span>{{ t("核心认知") }}</span>
            <code class="memory-core-file">memory.md</code>
          </div>
          <p class="memory-core-summary">{{ coreSummary }}</p>
          <p class="memory-core-meta">
            <span v-if="coreDream?.last_dream_at">{{ t("上次自动整理：{0}", { 0: formatStamp(coreDream.last_dream_at) }) }}</span>
            <span v-else>{{ t("还没有自动整理记录") }}</span>
            <span v-if="coreVersions.length">· {{ t("{0} 个历史版本", { 0: coreVersions.length }) }}</span>
          </p>
          <p v-if="coreNotice" class="full-area-note" role="status"><SundayStatusMark kind="notice" :size="18" /> {{ coreNotice }}</p>
          <div class="memory-core-actions">
            <button class="library-button library-button--primary" type="button" data-memory-core-open @click="openCore">{{ t("查看") }}</button>
            <button class="library-button" type="button" data-memory-core-edit @click="openEditor(coreItem)">{{ t("编辑") }}</button>
            <button
              class="library-button"
              type="button"
              data-memory-core-dream
              :disabled="coreBusy || coreDream?.enabled === false"
              @click="runDreamNow"
            >{{ t("立即整理") }}</button>
          </div>
        </article>

        <!-- ── 子文件夹 ── -->
        <!-- user:“确保视觉、功能和交互不退化”+(卡片内菜单的回车只操作菜单，不触发卡片打开)。 -->
        <div v-if="childFolders.length && !searching" class="folder-grid" role="list" data-memory-folders>
          <article
            v-for="folder in childFolders"
            :key="folder.path"
            class="folder-card"
            role="listitem"
            tabindex="0"
            :aria-label="t('打开文件夹 {0}', { 0: folder.name })"
            :data-memory-folder="folder.path"
            @click="goToFolder(folder.path)"
            @keydown.enter.self.prevent="goToFolder(folder.path)"
            @contextmenu="openFolderMenu($event, folder)"
          >
            <span class="folder-card-icon" aria-hidden="true"><Folder :size="18" :stroke-width="1.6" /></span>
            <span class="folder-card-name">{{ folder.name }}</span>
            <span class="folder-card-count">{{ folder.count }} {{ t("个条目") }}</span>
            <button class="card-menu-btn" type="button" :aria-label="t('{0} 的操作', { 0: folder.name })" @click.stop="openFolderMenu($event, folder)">
              <MoreHorizontal :size="15" :stroke-width="1.8" aria-hidden="true" />
            </button>
          </article>
        </div>

        <!-- user:“去找四个库中用户体验最差的点，处理掉”+(搜索没命中时说“没有匹配”并给一键清除，
             不再把“没匹配”说成“这片记忆还是空的”；搜索时文件夹让位给文件结果)。 -->
        <div v-if="searching && !listFiles.length" class="full-area-empty" data-memory-no-results>
          <SundayStatusMark class="full-area-empty-icon" kind="empty" />
          <h2 class="full-area-empty-title">{{ t("没有匹配的文件") }}</h2>
          <p class="full-area-empty-hint">{{ t("换个关键词，或清除筛选条件。") }}</p>
          <button class="library-button" type="button" data-memory-clear-filters @click="clearFilters">{{ t("清除筛选") }}</button>
        </div>

        <!-- ── 空态 ── -->
        <div v-else-if="!childFolders.length && !listFiles.length" class="full-area-empty" data-memory-empty>
          <SundayStatusMark class="full-area-empty-icon" kind="empty" />
          <h2 class="full-area-empty-title">{{ emptyTitle }}</h2>
          <p class="full-area-empty-hint">{{ emptyHint }}</p>
          <button class="library-button library-button--primary" type="button" data-memory-empty-create @click="openDialog('create-file')">{{ t("新建记忆") }}</button>
        </div>
        <p v-else-if="!listFiles.length" class="full-area-note tab-empty" data-memory-tab-empty>{{ t("这个文件夹里还没有记忆文件。") }}</p>

        <!-- ── 条目本体 ── -->
        <template v-if="listFiles.length">
          <div v-if="viewMode === 'grid'" class="plan-grid" role="list">
            <article
              v-for="file in listFiles"
              :key="file.path"
              class="plan-card"
              role="listitem"
              tabindex="0"
              :aria-label="t('打开 {0}', { 0: file.name })"
              :data-memory-entry="file.path"
              @click="openEntry(file)"
              @keydown.enter.self.prevent="openEntry(file)"
              @contextmenu="openEntryMenu($event, file)"
            >
              <div class="library-card-heading"><FileText :size="16" aria-hidden="true" /><h4 class="plan-card-title">{{ file.name }}</h4></div>
              <p v-if="file.summary" class="plan-card-summary">{{ file.summary }}</p>
              <button class="card-menu-btn" type="button" :aria-label="t('{0} 的操作', { 0: file.name })" @click.stop="openEntryMenu($event, file)">
                <MoreHorizontal :size="15" :stroke-width="1.8" aria-hidden="true" />
              </button>
              <div class="plan-card-foot">
                <span class="plan-card-time">{{ file.modified }}</span>
              </div>
            </article>
          </div>

          <ul v-else class="library-items" role="list">
            <li v-for="file in listFiles" :key="file.path">
              <div
                class="library-row"
                role="button"
                tabindex="0"
                :data-memory-entry="file.path"
                @click="openEntry(file)"
                @keydown.enter.self.prevent="openEntry(file)"
                @contextmenu="openEntryMenu($event, file)"
              >
                <div class="library-item-top">
                  <span class="library-item-title">{{ file.name }}</span>
                </div>
                <div class="library-item-bottom">
                  <span class="library-item-summary">{{ file.summary || t("（还没有内容）") }}</span>
                  <span class="library-item-time">{{ file.modified }}</span>
                </div>
                <button class="card-menu-btn" type="button" :aria-label="t('{0} 的操作', { 0: file.name })" @click.stop="openEntryMenu($event, file)">
                  <MoreHorizontal :size="15" :stroke-width="1.8" aria-hidden="true" />
                </button>
              </div>
            </li>
          </ul>
        </template>
        </template>
      </template>
    </template>

    <!-- ── 新建 / 重命名对话框 ── -->
    <!-- user:“统一与去重：建立统一的 Design Tokens 和可复用组件体系”+(命名表单共享结构，保留各页面的校验及提交)。 -->
    <Transition name="library-dialog">
      <LibraryNameDialog v-if="dialog" v-model="dialog.value" :title="dialogTitle" :field-label="dialog.kind === 'create-folder' ? t('文件夹名称') : t('记忆名称')" :placeholder="dialog.kind === 'create-folder' ? t('例如：偏好') : t('例如：用户偏好.md')" :busy="dialog.busy" :error="dialog.error" :submit-label="dialog.kind === 'rename' ? t('重命名') : t('创建')" :input-attrs="{ 'data-memory-dialog-input': dialog.kind }" :submit-attrs="{ 'data-memory-dialog-submit': '' }" data-memory-dialog @cancel="closeDialog" @submit="submitDialog" />
    </Transition>

    <!-- ── 删除确认 ── -->
    <!-- user:“统一与去重：建立统一的 Design Tokens 和可复用组件体系”+(保留目录及其中内容将被删除的完整警告)。 -->
    <LibraryConfirmDialog :open="Boolean(pendingDelete)" :title="pendingDelete?.is_dir ? t('删除文件夹') : t('删除记忆')" :aria-label="t('确认删除')" :confirm-label="t('删除')" :confirm-attrs="{ 'data-memory-confirm-delete': '' }" data-memory-confirm @cancel="cancelDelete" @confirm="confirmDelete" :busy="deleting" :error="deleteError">
      「{{ pendingDelete?.name }}{{ t("」将被删除") }}{{ pendingDelete?.is_dir ? t("，里面的条目也会一起删掉") : '' }}{{ t("，且无法恢复。") }}
    </LibraryConfirmDialog>

    <!-- ── 放弃未保存修改 ── -->
    <LibraryConfirmDialog :open="pendingDiscard" :title="t('放弃修改')" :aria-label="t('确认放弃修改')" :cancel-label="t('继续编辑')" :confirm-label="t('放弃修改')" :confirm-attrs="{ 'data-memory-discard-confirm': '' }" data-memory-discard @cancel="pendingDiscard = false" @confirm="discardEditor">
      「{{ selectedName }}{{ t("」还有没保存的内容，离开就会丢掉。") }}
    </LibraryConfirmDialog>

    <!-- ── 清空核心认知 ── -->
    <LibraryConfirmDialog :open="pendingClear" :title="t('清空核心认知')" :aria-label="t('确认清空核心认知')" :confirm-label="t('清空')" :confirm-attrs="{ 'data-memory-core-clear-confirm': '' }" data-memory-core-clear-dialog @cancel="pendingClear = false" @confirm="clearCore">
      {{ t("memory.md 会被清空，模型不再自动携带这份认知；历史版本仍可恢复，独立记忆文件不受影响。") }}
    </LibraryConfirmDialog>

    <!-- ── 恢复历史版本 ── -->
    <LibraryConfirmDialog :open="Boolean(pendingRestore)" :title="t('恢复历史版本')" :aria-label="t('确认恢复历史版本')" :confirm-label="t('恢复')" :confirm-attrs="{ 'data-memory-core-restore-confirm': '' }" data-memory-core-restore-dialog @cancel="pendingRestore = null" @confirm="restoreVersion(pendingRestore)">
      {{ t("将用 {0} 的内容替换当前 memory.md；当前内容会先存成一个新版本。", { 0: pendingRestore?.modified || '' }) }}
    </LibraryConfirmDialog>
  </div>
</template>

<script setup lang="ts">
import SundayStatusMark from '@/components/SundayStatusMark.vue'
import { useSplitKeyboardScope } from '@/split/keyboardScope'
const splitKeyboardActive = useSplitKeyboardScope()

import { t } from '@/i18n/index.ts'
import LibraryViewToggle from '@/components/LibraryViewToggle.vue'
import LibrarySearchField from '@/components/LibrarySearchField.vue'
import LibraryConfirmDialog from '@/components/LibraryConfirmDialog.vue'
import LibraryNameDialog from '@/components/LibraryNameDialog.vue'

/**
 * MemoryView — the 记忆 as one full-area view, shaped like the 资料库.
 *
 * Memory lives in plain files across locations: the global `<core config>/memory/`
 * and each project's `<work_root>/.lam/memory/`, already exposed over RPC as
 * tree / read / write / delete / rename / mkdir. This view is the browser for
 * them: the same toolbar, level-by-level folder walk, reader and editor the
 * library uses — which is why both render the shared `.library-surface` recipe.
 *
 * user:“库本身的全局与项目划分也仅是一个文件划分，无需单独做管理”+(位置清单把全局与
 * 各项目放在一起：进哪个位置才读哪个位置的记忆；全局/项目只是文件位置，不是两档管理)。
 *
 * `INDEX.md` is generated output and is never listed by the backend, so it
 * cannot be opened, edited or deleted from here either.
 */
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import {
  ArrowLeft,
  ChevronRight,
  BookOpen,
  Brain,
  FileText,
  Folder,
  Link2,
  MoreHorizontal,
  Plus,
  RefreshCw
} from 'lucide-vue-next'
import { marked, type Tokens } from 'marked'
import type { CoreDurableRequest } from '@/durable/api.ts'
import type { CoreProjectClient } from '@/projects/client.ts'
import type { CoreProject } from '@/projects/types.ts'
import FullAreaActions from '@/components/FullAreaActions.vue'
import DocumentEditor from '@/components/DocumentEditor.vue'
import MarkdownRenderer from '@/components/MarkdownRenderer.vue'
import { openContextMenu, type ContextMenuEntry } from '@/components/context-menu/index.ts'

/** One entry the memory RPC reports, path relative to its tier root. */
interface MemoryEntry {
  path: string
  is_dir: boolean
  size: number
  modified: string
  summary: string
}

/** A row the view works with: the entry plus the level it sits in. */
interface MemoryItem extends MemoryEntry {
  name: string
  /** The directory holding this entry ('' = the tier root) — files and folders alike. */
  dir: string
}

interface MemoryRead {
  content?: string
  links?: Array<{ kind: string; path: string; target: string; label: string }>
  backlinks?: Array<{ path: string }>
}

const memoryLinks = ref<NonNullable<MemoryRead['links']>>([])
const memoryBacklinks = ref<NonNullable<MemoryRead['backlinks']>>([])
const connectionsOpen = ref(false)
let readId = 0

const props = defineProps<{
  /** The host's durable RPC bridge (memory.* is served by the backend). */
  requestRpc: CoreDurableRequest
  /** The project list — the project tier's first level is which project. */
  client?: CoreProjectClient | null
  /** Desktop sends actions into the header band; phones render them in place. */
  bandActions?: boolean
  /** Phones have no memory RPC, so the view explains instead of pretending. */
  platform?: string
  /** 顶部条标题的根名：在资料库里这项叫「记忆」。 */
  rootLabel?: string
}>()

const emit = defineEmits<{
  back: []
  /** 顶部条标题跟随内部子页。 */
  heading: [payload: { title: string; subtitle: string }]
}>()

const scope = ref<'project' | 'global'>('project')
const entries = ref<MemoryEntry[]>([])
const loading = ref(false)
const error = ref('')

/** 项目档第一层：项目清单与当前进入的项目。 */
const projects = ref<CoreProject[]>([])
const projectsLoading = ref(false)
const projectsError = ref('')
const activeProject = ref<CoreProject | null>(null)
// Location owns action continuations; each refresh in that location owns its read results.
let locationId = 0
let reloadId = 0

const mode = ref<'listing' | 'reader' | 'editor'>('listing')
const openFolder = ref('')
const selected = ref<MemoryItem | null>(null)
const content = ref('')
const contentLoading = ref(false)
const contentError = ref('')
const deleting = ref(false)
const deleteError = ref('')

const draft = ref('')
const editorBaseline = ref('')
const editorLoading = ref(false)
const saving = ref(false)
const saveError = ref('')
const pendingDiscard = ref(false)
const editorInput = ref<HTMLTextAreaElement | null>(null)
const dirty = computed(() => draft.value !== editorBaseline.value)

const query = ref('')
type ViewMode = 'grid' | 'list'
const VIEW_STORAGE_KEY = 'lamtools.core.memory.view'
const viewMode = ref<ViewMode>(readStoredView())
function readStoredView(): ViewMode {
  try {
    return window.localStorage.getItem(VIEW_STORAGE_KEY) === 'list' ? 'list' : 'grid'
  } catch {
    return 'grid'
  }
}
watch(viewMode, (value) => {
  try {
    window.localStorage.setItem(VIEW_STORAGE_KEY, value)
  } catch { /* 无存储时仅当前会话生效 */ }
})

type DialogKind = 'create-file' | 'create-folder' | 'rename'
const dialog = ref<{ kind: DialogKind; value: string; error: string; busy: boolean; target?: MemoryItem } | null>(null)
const pendingDelete = ref<MemoryItem | null>(null)
watch(pendingDelete, () => { deleteError.value = '' })

/** 核心认知：档位根目录的 memory.md（L1），由后端自动注入，独立于普通条目。 */
const CORE_PATH = 'memory.md'
interface CoreVersion { id: string; size: number; modified: string }
interface CoreDream {
  enabled?: boolean
  last_dream_at?: string
  last_error?: string
  forgotten?: number
  sessions?: number
}
const coreContent = ref('')
const coreVersions = ref<CoreVersion[]>([])
const coreDream = ref<CoreDream | null>(null)
const coreBusy = ref(false)
const coreNotice = ref('')
const pendingClear = ref(false)
const pendingRestore = ref<CoreVersion | null>(null)
const isCoreSelected = computed(() => selected.value?.path === CORE_PATH)

function formatStamp(value: string): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const pad = (count: number) => String(count).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

const coreSummary = computed(() => {
  const lines = coreContent.value
    .split('\n')
    .map(text => text.trim())
    .filter(text => text && !text.startsWith('<!--'))
  // 卡片标题已经写了「核心认知」：摘要从第一句真正的内容开始，不重复 H1。
  const line = lines.find(text => !text.startsWith('#'))
    ?? lines.find(text => text.startsWith('#'))?.replace(/^#+\s*/, '')
  if (!line) return t("还没有形成核心认知：助手会在之后的使用中逐步积累。")
  return line.slice(0, 160)
})

/** 核心认知在阅读/编辑页里复用普通条目的形状，只是路径固定。 */
const coreItem = computed<MemoryItem>(() => ({
  path: CORE_PATH,
  is_dir: false,
  size: coreContent.value.length,
  modified: formatStamp(coreDream.value?.last_dream_at || ''),
  summary: coreSummary.value,
  name: CORE_PATH,
  dir: '',
}))

const isMobile = computed(() => props.platform === 'mobile')
/** 项目档还没进入具体项目时，展示的是项目清单这一层。 */
const atProjectLevel = computed(() => scope.value === 'project' && !activeProject.value)
const insideProject = computed(() => scope.value === 'project' && Boolean(activeProject.value))
const activeProjectName = computed(() => activeProject.value?.name ?? '')
const viewNote = computed(() => (isMobile.value
  ? t("手机端还没有接入记忆目录：在会话里让助手用记忆工具整理，或连上桌面端在这里浏览。")
  : ''))
const canWrite = computed(() => scope.value === 'global' || Boolean(activeProject.value))
const tierSubtitle = computed(() => {
  if (scope.value === 'global') return t("跨项目共享的记忆 — 模型在会话里读它，你在这里整理它。")
  if (activeProject.value) return t("只属于「{0}」的记忆 — 模型在会话里读它，你在这里整理它。", { 0: activeProject.value.name })
  return t("全局与各项目的记忆都在这里 — 选一个位置进去看。")
})

/** 项目清单层的搜索框过滤的是项目，不是文件。 */
const filteredProjects = computed(() => {
  const keyword = query.value.trim().toLowerCase()
  return projects.value.filter(project => !keyword || project.name.toLowerCase().includes(keyword))
})
const projectsEmptyTitle = computed(() => (query.value.trim() ? t("没有匹配的项目") : t("还没有项目有记忆")))
const projectsEmptyHint = computed(() => (query.value.trim() ? t("换个关键词再试。") : t("在会话里让助手写下记忆，它就会出现在这里。")))

function parentOf(path: string): string {
  return path.includes('/') ? path.slice(0, path.lastIndexOf('/')) : ''
}
function nameOf(path: string): string {
  return path.split('/').pop() || path
}

/** 一个条目所在的层：父目录。文件夹和文件用的是同一个键。 */
function locate(path: string): { name: string; dir: string } {
  return { name: nameOf(path), dir: parentOf(path) }
}

const items = computed<MemoryItem[]>(() => entries.value.map(entry => ({
  ...entry,
  ...locate(entry.path),
})))

/** 直接位于当前层的文件夹。 */
const childFolders = computed(() => items.value
  .filter(item => item.is_dir && item.dir === openFolder.value)
  .map(item => ({
    name: item.name,
    path: item.path,
    count: items.value.filter(other => !other.is_dir && other.path.startsWith(`${item.path}/`)).length,
  })))

const listFiles = computed(() => {
  const keyword = query.value.trim().toLowerCase()
  return items.value
    .filter(item => !item.is_dir && item.dir === openFolder.value)
    .filter(item => !keyword
      || item.name.toLowerCase().includes(keyword)
      || item.summary.toLowerCase().includes(keyword))
})

/** 搜索时文件夹让位给文件结果；空态据此区分“没匹配”与“这片记忆是空的”。 */
const searching = computed(() => Boolean(query.value.trim()))

const folderTrail = computed(() => {
  const parts = openFolder.value ? openFolder.value.split('/') : []
  return parts.map((name, index) => ({ name, dir: parts.slice(0, index + 1).join('/') }))
})

const selectedName = computed(() => selected.value?.name ?? '')
const isMarkdownMemory = computed(() => /\.(md|markdown)$/i.test(selectedName.value))
const repeatedMemoryTitle = computed(() => {
  const heading = content.value.trimStart().match(/^#\s+(.+)$/m)
  return heading?.index === 0 && heading[1].trim() === selectedName.value.replace(/\.(md|markdown)$/i, '')
})
const readableMemories = computed(() => new Map([coreItem.value, ...items.value.filter(item => !item.is_dir)].map(item => [item.path, item])))
const outgoingMemories = computed(() => {
  const links = new Map<string, { item: MemoryItem; label: string }>()
  for (const link of memoryLinks.value) {
    const item = link.kind === 'note' ? readableMemories.value.get(link.path) : undefined
    if (item && !links.has(item.path)) links.set(item.path, { item, label: link.label || item.name })
  }
  return [...links.values()]
})
const incomingMemories = computed(() => [...new Set(memoryBacklinks.value.map(link => link.path))]
  .flatMap(path => {
    const item = readableMemories.value.get(path)
    return item ? [item] : []
  }))
const readingSummary = computed(() => {
  if (content.value.trim().length < 160) return ''
  const firstParagraph = isMarkdownMemory.value
    ? marked.lexer(content.value).find((token): token is Tokens.Paragraph => token.type === 'paragraph')?.text
    : content.value.trim().split(/\r?\n\s*\r?\n/, 1)[0]
  const excerpt = firstParagraph?.replace(/\[\[([^\]|]+)(?:\|([^\]]+))?\]\]/g, (_match, target: string, label?: string) => label || target)
    .replace(/!?\[([^\]]+)\]\([^)]+\)/g, '$1').replace(/[*`~]/g, '').replace(/\s+/g, ' ').trim()
  if (!excerpt) return ''
  return excerpt.length > 140 ? excerpt.slice(0, 140) + '…' : excerpt
})

function openInlineMemory(event: MouseEvent): void {
  const prefix = '#library-note='
  const href = (event.target as Element)?.closest('a')?.getAttribute('href') || ''
  if (!href.startsWith(prefix)) return
  event.preventDefault()
  let target: string
  try { target = decodeURIComponent(href.slice(prefix.length)) } catch { return }
  const link = memoryLinks.value.find(link => link.kind === 'note' && link.target === target)
  const item = link && readableMemories.value.get(link.path)
  if (item) openEntry(item)
}
const rootLabel = computed(() => props.rootLabel || t("记忆"))

const emptyTitle = computed(() => {
  if (openFolder.value) return t("这个文件夹还是空的")
  return coreContent.value.trim() ? t("还没有独立的记忆文件") : t("这片记忆还是空的")
})
const emptyHint = computed(() => {
  if (openFolder.value) return t("写点什么，助手下次就会读到它。")
  return coreContent.value.trim()
    ? t("核心认知已经就绪；更细的知识会在这里按主题生成文件。")
    : t("记忆就是普通文件：写在这里的，助手在之后的每个会话里都能读到。")
})

function rpcParams(extra: Record<string, unknown> = {}): Record<string, unknown> {
  if (scope.value === 'global') return { scope: 'global', ...extra }
  const workRoot = activeProject.value?.workRoot
  return { scope: 'project', ...(workRoot ? { work_root: workRoot } : {}), ...extra }
}

async function rpc<T>(method: string, extra: Record<string, unknown> = {}): Promise<T> {
  if (scope.value === 'project' && !activeProject.value?.workRoot) {
    throw new Error(t("先进入一个项目，再操作它的记忆"))
  }
  return await props.requestRpc(method, rpcParams(extra)) as T
}

async function loadProjects(id: number): Promise<void> {
  projectsLoading.value = true
  projectsError.value = ''
  try {
    if (!props.client) throw new Error(t("项目列表不可用，无法进入项目记忆"))
    const all = await props.client.list()
    if (id !== reloadId) return
    // 只显示真正存有记忆的项目：后端纯探测，不建目录、不生成索引。
    const result = await props.requestRpc('memory.projects', {
      projects: all.map(project => ({ id: project.id, name: project.name, work_root: project.workRoot })),
    }) as { projects?: Array<{ id?: string }> }
    if (id !== reloadId) return
    const withMemory = new Set((result.projects || []).map(project => String(project.id)))
    projects.value = all.filter(project => withMemory.has(project.id))
  } catch (cause) {
    if (id === reloadId) projectsError.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    if (id === reloadId) projectsLoading.value = false
  }
}

async function reload(): Promise<void> {
  if (isMobile.value) return
  const id = ++reloadId
  if (atProjectLevel.value) {
    await loadProjects(id)
    return
  }
  if (insideProject.value && !activeProject.value?.workRoot) return
  loading.value = true
  error.value = ''
  try {
    const [result] = await Promise.all([
      rpc<{ entries?: MemoryEntry[] }>('memory.tree'),
      loadCore(id),
    ])
    if (id !== reloadId) return
    entries.value = result.entries || []
    if (openFolder.value && !items.value.some(item => item.is_dir && item.path === openFolder.value)) {
      openFolder.value = ''
    }
    if (selected.value) {
      const fresh = items.value.find(item => item.path === selected.value?.path)
      if (isCoreSelected.value) selected.value = coreItem.value
      else if (fresh) selected.value = fresh
      else clearSelection()
    }
  } catch (cause) {
    if (id === reloadId) error.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    if (id === reloadId) loading.value = false
  }
}

function changeLocation(nextScope: 'project' | 'global', project: CoreProject | null): void {
  ++locationId
  ++reloadId
  scope.value = nextScope
  activeProject.value = project
  openFolder.value = ''
  query.value = ''
  mode.value = 'listing'
  clearSelection()
  entries.value = []
  loading.value = false
  error.value = ''
  projectsLoading.value = false
  projectsError.value = ''
  resetCore()
  coreBusy.value = false
  coreNotice.value = ''
  pendingClear.value = false
  pendingRestore.value = null
  pendingDelete.value = null
  dialog.value = null
  editorLoading.value = false
  saving.value = false
  void reload()
}

/** 进入全局记忆：它只是位置清单里的一个位置，不是另一套管理模式。 */
function enterGlobal(): void {
  if (scope.value !== 'global') changeLocation('global', null)
}

/** 回到位置清单（全局 + 各项目）。 */
function leaveLocation(): void {
  changeLocation('project', null)
}

/** 项目档第一层 → 第二层：进入某个项目的记忆。 */
function enterProject(project: CoreProject): void {
  if (activeProject.value?.id === project.id && activeProject.value.workRoot === project.workRoot) return
  changeLocation('project', project)
}

/** 退回项目清单这一层。 */
function exitProject(): void {
  if (!activeProject.value) return
  leaveLocation()
}

function resetCore(): void {
  coreContent.value = ''
  coreVersions.value = []
  coreDream.value = null
}

async function loadCore(id: number): Promise<void> {
  coreBusy.value = true
  try {
    const result = await rpc<{ content?: string; versions?: CoreVersion[]; dream?: CoreDream }>('memory.core.get')
    if (id !== reloadId) return
    coreContent.value = result.content ?? ''
    coreVersions.value = result.versions ?? []
    coreDream.value = result.dream ?? null
  } catch {
    // 卡片只是入口；读不到时不挡住普通记忆的浏览。
    if (id === reloadId) resetCore()
  } finally {
    if (id === reloadId) coreBusy.value = false
  }
}

function openCore(): void {
  openEntry(coreItem.value)
}

async function runDreamNow(): Promise<void> {
  const location = locationId
  coreNotice.value = ''
  try {
    const result = await rpc<{ accepted?: boolean; reason?: string }>('memory.dream.run')
    if (location !== locationId) return
    coreNotice.value = result.accepted
      ? t("已开始整理记忆，整理完成后核心认知会更新。")
      : t("暂时无法开始整理（{0}）。", { 0: result.reason || 'unavailable' })
  } catch (cause) {
    if (location === locationId) coreNotice.value = cause instanceof Error ? cause.message : String(cause)
  }
}

async function clearCore(): Promise<void> {
  if (!pendingClear.value) return
  const location = locationId
  pendingClear.value = false
  coreNotice.value = ''
  try {
    await rpc('memory.core.clear', {})
  } catch (cause) {
    if (location === locationId) coreNotice.value = cause instanceof Error ? cause.message : String(cause)
    return
  }
  if (location !== locationId) return
  clearSelection()
  mode.value = 'listing'
  await reload()
}

async function restoreVersion(version: CoreVersion | null): Promise<void> {
  pendingRestore.value = null
  if (!version) return
  const location = locationId
  coreNotice.value = ''
  try {
    await rpc('memory.core.restore', { version: version.id })
  } catch (cause) {
    if (location === locationId) coreNotice.value = cause instanceof Error ? cause.message : String(cause)
    return
  }
  if (location !== locationId) return
  await reload()
  if (location === locationId && mode.value === 'reader' && selected.value?.path === CORE_PATH) {
    selected.value = coreItem.value
    await loadContent()
  }
}

async function loadContent(): Promise<void> {
  const entry = selected.value
  if (!entry) return
  const id = ++readId
  contentLoading.value = true
  contentError.value = ''
  memoryLinks.value = []
  memoryBacklinks.value = []
  try {
    const result = entry.path === CORE_PATH
      ? await rpc<MemoryRead>('memory.core.get', { include_links: true })
      : await rpc<MemoryRead>('memory.read', { path: entry.path, include_links: true })
    if (id !== readId) return
    content.value = result.content ?? ''
    memoryLinks.value = result.links ?? []
    memoryBacklinks.value = result.backlinks ?? []
  } catch (cause) {
    if (id === readId) contentError.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    if (id === readId) contentLoading.value = false
  }
}

function openEntry(item: MemoryItem): void {
  selected.value = item
  content.value = ''
  contentError.value = ''
  mode.value = 'reader'
  void loadContent()
}

async function openEditor(item: MemoryItem): Promise<void> {
  const id = ++readId
  contentLoading.value = false
  selected.value = item
  content.value = ''
  contentError.value = ''
  saveError.value = ''
  pendingDiscard.value = false
  mode.value = 'editor'
  draft.value = ''
  editorBaseline.value = ''
  editorLoading.value = true
  try {
    const result = item.path === CORE_PATH
      ? await rpc<{ content?: string }>('memory.core.get', {})
      : await rpc<{ content?: string }>('memory.read', { path: item.path })
    if (id !== readId) return
    content.value = result.content ?? ''
    draft.value = content.value
    editorBaseline.value = content.value
  } catch (cause) {
    if (id === readId) saveError.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    if (id === readId) {
      editorLoading.value = false
      void nextTick(() => { if (id === readId) editorInput.value?.focus() })
    }
  }
}

async function saveEditor(): Promise<void> {
  const entry = selected.value
  if (!entry || saving.value || !dirty.value) return
  const location = locationId
  saving.value = true
  saveError.value = ''
  try {
    if (entry.path === CORE_PATH) {
      await rpc('memory.core.set', { content: draft.value })
    } else {
      await rpc('memory.write', { path: entry.path, content: draft.value })
    }
  } catch (cause) {
    if (location === locationId) saveError.value = cause instanceof Error ? cause.message : String(cause)
    return
  } finally {
    if (location === locationId) saving.value = false
  }
  if (location !== locationId) return
  content.value = draft.value
  editorBaseline.value = draft.value
  await reload()
  if (location !== locationId) return
  // 保存后回到阅读页：该看的是结果，而不是刚写完的原文。
  const fresh = items.value.find(item => item.path === entry.path)
  if (fresh) selected.value = fresh
  else if (entry.path === CORE_PATH) selected.value = coreItem.value
  mode.value = 'reader'
  await loadContent()
}

function requestCloseEditor(): void {
  if (dirty.value) {
    pendingDiscard.value = true
    return
  }
  leaveEditor()
}

function discardEditor(): void {
  pendingDiscard.value = false
  leaveEditor()
}

function leaveEditor(): void {
  draft.value = ''
  editorBaseline.value = ''
  saveError.value = ''
  mode.value = 'reader'
  void loadContent()
}

function clearSelection(): void {
  ++readId
  contentLoading.value = false
  connectionsOpen.value = false
  memoryLinks.value = []
  memoryBacklinks.value = []
  selected.value = null
  content.value = ''
  contentError.value = ''
  draft.value = ''
  editorBaseline.value = ''
  saveError.value = ''
  pendingDiscard.value = false
}

function removeSelected(): void {
  if (!selected.value || deleting.value) return
  deleteError.value = ''
  pendingDelete.value = selected.value
}

function cancelDelete(): void {
  if (deleting.value) return
  pendingDelete.value = null
  deleteError.value = ''
}

async function confirmDelete(): Promise<void> {
  const entry = pendingDelete.value
  if (!entry || deleting.value) return
  const location = locationId
  deleting.value = true
  deleteError.value = ''
  try {
    await rpc('memory.delete', { path: entry.path })
    if (location === locationId && pendingDelete.value === entry) {
      pendingDelete.value = null
      if (selected.value?.path === entry.path) {
        clearSelection()
        mode.value = 'listing'
      }
    }
    if (location === locationId) await reload()
  } catch (cause) {
    if (location === locationId && pendingDelete.value === entry) {
      deleteError.value = cause instanceof Error ? cause.message : String(cause)
    }
  } finally {
    deleting.value = false
  }
}

const dialogTitle = computed(() => {
  if (!dialog.value) return ''
  if (dialog.value.kind === 'create-folder') return t("新建文件夹")
  if (dialog.value.kind === 'rename') return t("重命名")
  return t("新建记忆")
})

function openDialog(kind: DialogKind, target?: MemoryItem): void {
  dialog.value = {
    kind,
    value: kind === 'rename' ? (target ? target.name : '') : '',
    error: '',
    busy: false,
    target,
  }
}

function closeDialog(): void {
  dialog.value = null
}

async function submitDialog(): Promise<void> {
  const current = dialog.value
  if (!current || current.busy || !current.value.trim()) return
  const location = locationId
  if (!canWrite.value) {
    current.error = t("先进入一个项目")
    return
  }
  const name = current.value.trim().replace(/^\/+|\/+$/g, '')
  if (!name || name.includes('/')) {
    current.error = t("名称不能包含路径分隔符")
    return
  }
  const path = openFolder.value ? `${openFolder.value}/${name}` : name
  current.busy = true
  current.error = ''
  try {
    if (current.kind === 'create-folder') {
      await rpc('memory.mkdir', { path })
      if (location !== locationId) return
      await reload()
      if (location !== locationId || dialog.value !== current) return
      closeDialog()
      return
    }
    if (current.kind === 'create-file') {
      const filePath = name.toLowerCase().endsWith('.md') ? path : `${path}.md`
      await rpc('memory.write', { path: filePath, content: '' })
      if (location !== locationId) return
      await reload()
      if (location !== locationId || dialog.value !== current) return
      closeDialog()
      const created = items.value.find(item => item.path === filePath)
      if (created) await openEditor(created)
      return
    }
    if (current.kind === 'rename' && current.target) {
      const target = current.target
      const parent = target.dir
      const renamed = parent ? `${parent}/${name}` : name
      if (renamed !== target.path) await rpc('memory.rename', { path: target.path, new_path: renamed })
      if (location !== locationId) return
      await reload()
      if (location !== locationId || dialog.value !== current) return
      closeDialog()
      return
    }
  } catch (cause) {
    if (dialog.value === current) current.error = cause instanceof Error ? cause.message : String(cause)
  } finally {
    if (dialog.value === current) current.busy = false
  }
}

function openEntryMenu(event: MouseEvent, item: MemoryItem): void {
  const location = locationId
  openContextMenu({
    event,
    items: [
      { id: 'open', get label() { return t("打开") }, action: () => { if (location === locationId) openEntry(item) } },
      { id: 'edit', get label() { return t("编辑") }, action: () => { if (location === locationId) void openEditor(item) } },
      { type: 'separator' as const, id: 'sep' },
      { id: 'rename', get label() { return t("重命名") }, action: () => { if (location === locationId) openDialog('rename', item) } },
      { id: 'delete', get label() { return t("删除") }, destructive: true, action: () => { if (location === locationId) pendingDelete.value = item } },
    ],
    ownerId: `memory-entry:${item.path}`,
    ariaLabel: t("{0} 的操作", { 0: item.name }),
    panelAttributes: { 'data-memory-menu': item.path },
  })
}

function openFolderMenu(event: MouseEvent, folder: { name: string; path: string; count: number }): void {
  const location = locationId
  openContextMenu({
    event,
    items: [
      { id: 'open', get label() { return t("打开文件夹") }, action: () => { if (location === locationId) goToFolder(folder.path) } },
      { id: 'new-file', get label() { return t("在里面新建记忆") }, action: () => { if (location !== locationId) return; goToFolder(folder.path); openDialog('create-file') } },
      { id: 'new-folder', get label() { return t("在里面新建文件夹") }, action: () => { if (location !== locationId) return; goToFolder(folder.path); openDialog('create-folder') } },
      { type: 'separator' as const, id: 'sep' },
      { id: 'rename', get label() { return t("重命名") }, action: () => { if (location === locationId) openDialog('rename', folderItem(folder)) } },
      {
        id: 'delete',
        label: folder.count > 0 ? t("删除文件夹（含里面全部条目）") : t("删除文件夹"),
        destructive: true,
        action: () => { if (location === locationId) pendingDelete.value = folderItem(folder) },
      },
    ],
    ownerId: `memory-folder:${folder.path}`,
    ariaLabel: t("{0} 的操作", { 0: folder.name }),
    panelAttributes: { 'data-memory-folder-menu': folder.path },
  })
}

function folderItem(folder: { name: string; path: string }): MemoryItem {
  return {
    path: folder.path,
    is_dir: true,
    size: 0,
    modified: '',
    summary: '',
    ...locate(folder.path),
  }
}

function goToFolder(dir: string): void {
  openFolder.value = dir
  query.value = ''
}

/** 搜索没命中时的出口：清掉关键词，回到这一层的全部条目。 */
function clearFilters(): void {
  query.value = ''
}

function truncateTitle(text: string): string {
  return text.length > 24 ? `${text.slice(0, 24)}…` : text
}

/* ---- 返回层级 ---- */
function handleBack(): boolean {
  if (mode.value === 'editor') {
    requestCloseEditor()
    return true
  }
  if (mode.value === 'reader') {
    mode.value = 'listing'
    clearSelection()
    return true
  }
  if (openFolder.value) {
    openFolder.value = openFolder.value.includes('/')
      ? openFolder.value.slice(0, openFolder.value.lastIndexOf('/'))
      : ''
    return true
  }
  if (insideProject.value) {
    exitProject()
    return true
  }
  if (scope.value === 'global') {
    leaveLocation()
    return true
  }
  return false
}
function onBackClick(): void {
  if (!handleBack()) emit('back')
}
// user:“内置文本编辑器”+(通用分屏关闭前可保存或保留记忆草稿)。
defineExpose({ handleBack, isEditing: () => mode.value === 'editor', hasUnsavedChanges: () => dirty.value || saving.value, savePendingChanges: async () => { if (saving.value) return false; const location = locationId; await saveEditor(); return location === locationId && !dirty.value }, discardPendingChanges: leaveEditor })

const heading = computed(() => {
  const root = rootLabel.value
  const location = activeProject.value?.name ?? (scope.value === 'global' ? t("全局记忆") : '')
  const project = location ? `${location} › ` : ''
  if (mode.value === 'editor' && selected.value) {
    return { title: t("{0} › {1}编辑 {2}", { 0: root, 1: project, 2: truncateTitle(selectedName.value) }), subtitle: '' }
  }
  if (mode.value === 'reader' && selected.value) {
    return { title: `${root} › ${project}${truncateTitle(selectedName.value)}`, subtitle: '' }
  }
  if (openFolder.value) {
    return { title: `${root} › ${project}${folderTrail.value.map(step => step.name).join(' › ')}`, subtitle: '' }
  }
  if (location) {
    return { title: `${root} › ${location}`, subtitle: tierSubtitle.value }
  }
  return { title: root, subtitle: tierSubtitle.value }
})
watch(heading, (value) => emit('heading', { ...value }), { immediate: true })

function onKeydown(event: KeyboardEvent): void {
  if (!splitKeyboardActive()) return
  if (event.key !== 'Escape') return
  if (pendingDiscard.value) { pendingDiscard.value = false; return }
  if (pendingDelete.value) { cancelDelete(); return }
  if (dialog.value) { closeDialog(); return }
  onBackClick()
}

onMounted(() => {
  document.addEventListener('keydown', onKeydown)
  void reload()
})

onUnmounted(() => {
  ++locationId
  ++reloadId
  ++readId
  document.removeEventListener('keydown', onKeydown)
})
</script>

<style scoped>
.memory-reading-summary, .memory-connections {
  width: 100%;
}
.memory-repeated-title :deep(.markdown-body > h1:first-child) { display: none; }
.memory-reading-summary {
  padding: var(--space-3) var(--space-4);
  border: 1px solid var(--theme-main-border);
  border-radius: var(--radius);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: var(--theme-main-soft-background);
}
.memory-reading-summary p { margin: var(--space-1) 0 0; line-height: 1.55; }
.memory-connection-group { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2); margin-top: var(--space-2); }
.memory-connection-group h3 { width: 100%; margin: 0; font-size: var(--font-size-sm, .875rem); }
/* 版面样式共用 styles/library-surface.css；这里只放记忆独有的部分。 */
.memory-core-card {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  margin-bottom: var(--space-3);
  padding: var(--space-3);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: color-mix(in srgb, var(--text) 3%, transparent);
}

.memory-core-head {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-weight: 600;
}

.memory-core-file {
  font-family: var(--font-mono);
  font-size: 12px;
  opacity: 0.7;
}

.memory-core-summary {
  margin: 0;
  color: var(--text-secondary, inherit);
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
  overflow-wrap: anywhere;
}

.memory-core-meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin: 0;
  font-size: 12px;
  opacity: 0.72;
}

.memory-core-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.memory-core-panel {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding: var(--space-3) 0;
  border-bottom: 1px solid var(--border);
}

.memory-core-versions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  font-size: 12px;
}
.memory-core-history > summary { width: fit-content; cursor: pointer; font-size: 12px; }
.memory-core-history .memory-core-versions { margin-top: var(--space-2); }
.library-workspace-page .memory-core-card { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: start; }
.library-workspace-page .memory-core-card > :not(.memory-core-actions) { grid-column: 1; }
.library-workspace-page .memory-core-card .memory-core-actions { grid-column: 2; grid-row: 1 / span 3; align-self: center; }
/* user:“标题是歪的”+(阅读页在同一栏里排标题、路径、历史和正文)。 */
.memory-view.library-workspace-page .library-reader { width: min(100%, 44rem); }
.library-workspace-page .library-reader > .library-document { width: 100%; max-width: none; }
@container library-workspace (max-width: 650px) {
  .library-workspace-page .memory-core-card { grid-template-columns: minmax(0, 1fr); }
  .library-workspace-page .memory-core-card .memory-core-actions { grid-column: 1; grid-row: auto; }
}
.memory-plain {
  margin: 0;
  padding: var(--space-3);
  border-radius: var(--radius);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: var(--theme-main-sunken-background, color-mix(in srgb, var(--text) 6%, transparent));
  font-family: var(--font-mono);
  font-size: 13px;
  line-height: 1.7;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
</style>
