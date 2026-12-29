<template>
  <section
    ref="rootEl"
    class="materials-view"
    data-materials-view
    :aria-busy="loading"
    :style="{ '--library-zoom': String(zoom) }"
    @wheel="onZoomWheel"
  >
    <!-- ── 大标题 + 右侧一整条工具 ── -->
    <header class="materials-head">
      <h1 v-if="!hideHeading" class="materials-title" data-section-heading>{{ t("资料库") }}</h1>
      <div class="materials-tools">
        <!-- user:“库本身的全局与项目划分也仅是一个文件划分”+(库默认看全部项目；项目只是筛选与归属，
             不要求先选中项目才能看库)。 -->
        <!-- user:“全修，但是不要过度工程化”+(单项目也用现有筛选器进入该项目的归档文件夹)。 -->
        <!-- user:“下拉菜单不要用原生的”+(项目筛选使用应用内菜单)。 -->
        <UiSelect
          v-if="projectOptions.length"
          v-model="projectFilter"
          class="materials-project-filter"
          :options="projectMenuOptions"
          :menu-min-width="160"
          :aria-label="t('按项目筛选')"
          :title="t('按项目筛选')"
          data-materials-project-filter
        />
        <button class="icon-button" type="button" :aria-label="sortLabel" :title="sortLabel" data-materials-sort @click="toggleSort">
          <ArrowDownWideNarrow :size="16" :stroke-width="1.8" aria-hidden="true" />
        </button>
        <!-- user:“统一与去重：建立统一的 Design Tokens 和可复用组件体系”+(共享视图切换并保留本页的状态与保存方式)。 -->
        <LibraryViewToggle v-model="view" data-materials-view-toggle />
        <!-- user:“统一与去重：建立统一的 Design Tokens 和可复用组件体系”+(共享搜索框并保留本页查询和无障碍标签)。 -->
        <LibrarySearchField v-model="query" :label="t('搜索资料库')" :input-attrs="{ 'data-materials-search': '' }" class="materials-search" />
        <button class="library-button library-button--primary materials-new" type="button" :disabled="!projectId || !uploadFiles || uploading" :title="projectId ? t('上传到当前项目') : t('先进入一个项目')" data-materials-new @click="uploadHere">
          <Plus :size="14" :stroke-width="1.8" aria-hidden="true" />
          {{ uploading ? t("上传中…") : t("新建") }}
        </button>
      </div>
    </header>

    <!-- ── 一句实话：有多少、占多大。没有配额体系，所以不做"已满/升级"。 ── -->
    <p v-if="!loading && !error" class="materials-usage" data-materials-usage>
      {{ statsLine }}
    </p>

    <!-- 打开失败这类动作错误：就近提示，不顶掉整面墙。 -->
    <p v-if="actionError" class="full-area-note full-area-note--error" role="alert" data-materials-action-error><SundayStatusMark kind="error" :size="18" />
      {{ actionError }}<button class="library-link" type="button" @click="actionError = ''">{{ t("知道了") }}</button><ErrorFeedback area="Library / Action" :error="actionError" />
    </p>

    <!-- ── 药丸筛选页签 ── -->
    <div class="filter-tabs" role="group" :aria-label="t('筛选资料')" data-materials-tabs>
      <button
        v-for="tab in tabs"
        :key="tab.id"
        type="button"
        :class="{ active: activeTab === tab.id }"
        :aria-pressed="activeTab === tab.id"
        :data-materials-tab="tab.id"
        @click="selectTab(tab.id)"
      >{{ tab.label }}</button>
      <UiSelect v-model="minRating" :options="ratingOptions" :menu-min-width="144"
        :aria-label="t('按最低星级筛选')" data-materials-rating-filter />
    </div>

    <!-- user:“让库能打 tag”+(标签是检索键：点一个标签就只看带它的条目)。 -->
    <div v-if="allTags.length" class="filter-tabs material-tag-filter" role="group" :aria-label="t('标签')" data-materials-tag-filter>
      <button
        v-for="tag in allTags"
        :key="tag"
        type="button"
        :class="{ active: activeTag === tag }"
        :aria-pressed="activeTag === tag"
        :data-materials-tag="tag"
        @click="activeTag = activeTag === tag ? '' : tag"
      >{{ tag }}</button>
    </div>

    <!-- ── 文件夹里：面包屑 + 这一层的内容 ── -->
    <nav v-if="openFolder" class="library-crumb materials-crumb" data-materials-crumb :aria-label="t('位置')">
      <button type="button" class="crumb-link" @click="goToFolder('')">{{ t("资料库") }}</button>
      <template v-for="(step, index) in folderTrail" :key="step.dir">
        <span class="crumb-sep" aria-hidden="true">›</span>
        <button
          type="button"
          class="crumb-link"
          :class="{ 'crumb-link--current': index === folderTrail.length - 1 }"
          :data-materials-crumb-step="step.dir"
          @click="goToFolder(step.dir)"
        >{{ step.name }}</button>
      </template>
    </nav>

    <!-- 层内：这一层下面的子层，一条可点的入口；数字同样是子层的直属文件数 -->
    <nav
      v-if="openFolder && activeTab === 'folders' && childFolders.length"
      class="folder-chips"
      data-materials-subfolders
      :aria-label="t('子层')"
    >
      <button
        v-for="folder in childFolders"
        :key="folder.path"
        type="button"
        class="folder-chip"
        :data-materials-subfolder="folder.path"
        @click="goToFolder(folder.path)"
      >
        <Folder :size="13" :stroke-width="1.7" aria-hidden="true" />
        <span class="folder-chip-name">{{ folder.name }}</span>
        <span class="folder-chip-count">{{ folder.count }}</span>
      </button>
    </nav>

    <p v-if="!projectId && !projectOptions.length" class="full-area-note">{{ t("还没有项目 — 先建一个项目，资料库会把文件归到它下面。") }}</p>
    <p v-else-if="loading && !items.length" class="full-area-note" role="status"><SundayStatusMark kind="loading" :size="18" /> {{ t("正在读取资料库…") }}</p>
    <p v-else-if="error" class="full-area-note full-area-note--error" role="alert"><SundayStatusMark kind="error" :size="18" />
      {{ error }}<button class="library-link" type="button" @click="reload">{{ t("重试") }}</button><ErrorFeedback area="Library / Load" :error="error" />
    </p>

    <template v-else>
      <!-- 文件夹页签：这一层有哪些归档 -->
      <div v-if="activeTab === 'folders' && !openFolder && childFolders.length && !filteringCards" class="folder-grid" role="list" data-materials-folders>
        <article
          v-for="folder in childFolders"
          :key="folder.path"
          class="folder-card"
          role="listitem"
          tabindex="0"
          :aria-label="t('打开文件夹 {0}', { 0: folder.name })"
          :data-materials-folder="folder.path"
          @click="goToFolder(folder.path)"
          @keydown.enter.prevent="goToFolder(folder.path)"
        >
          <span class="folder-card-icon" aria-hidden="true"><Folder :size="18" :stroke-width="1.6" /></span>
          <span class="folder-card-name">{{ folder.name }}</span>
          <span class="folder-card-count">{{ folder.count }} {{ t("个文件") }}</span>
        </article>
      </div>
      <p v-else-if="activeTab === 'folders' && !childFolders.length && !openFolder && !filteringCards" class="full-area-note tab-empty" data-materials-folders-empty>{{ t("还没有归档 — 在文件卡片的菜单里「归到文件夹」就会出现在这里。") }}</p>

      <!-- user:“去找四个库中用户体验最差的点，处理掉”+(筛选没命中时说清楚是“没有匹配”，
           并给一键清除；不再把“没匹配”冒充成“库是空的”，也不再因为存在文件夹而留白)。 -->
      <div v-else-if="!visible.length && hasFilter" class="full-area-empty" data-materials-no-results>
        <SundayStatusMark class="full-area-empty-icon" kind="empty" />
        <h2 class="full-area-empty-title">{{ t("没有匹配的文件") }}</h2>
        <p class="full-area-empty-hint">{{ t("换个关键词，或清除筛选条件。") }}</p>
        <button class="library-button" type="button" data-materials-clear-filters @click="clearFilters">{{ t("清除筛选") }}</button>
      </div>

      <!-- 空态：只有这一层既没有直属文件、也没有子层时才算空 -->
      <div v-else-if="!visible.length && !childFolders.length" class="full-area-empty" data-materials-empty>
        <SundayStatusMark class="full-area-empty-icon" kind="empty" />
        <h2 class="full-area-empty-title">{{ emptyTitle }}</h2>
        <p class="full-area-empty-hint">{{ t("上传文件，或让助手把要留存的产出归入资料库。") }}</p>
        <button class="library-button library-button--primary" type="button" data-materials-empty-upload :disabled="!uploadFiles || uploading" @click="uploadHere">{{ t("上传文件") }}</button>
      </div>

      <!-- 卡片墙（网格 = 多列瀑布流，贴近参考图里的错落；列表 = 行式） -->
      <div v-else-if="view === 'grid' && visible.length" class="materials-grid" role="list" data-materials-drag-surface
        @pointerdown="onDragPointerDown"
        @pointermove="onDragPointerMove"
        @pointerup="onDragPointerUp"
        @pointercancel="onDragPointerUp"
      >
        <article
          v-for="item in visible"
          :key="item.artifact_id"
          class="material-card"
          :class="{ 'material-card--selected': selectedSet.has(item.artifact_id) }"
          role="listitem"
          tabindex="0"
          :aria-label="t('打开 {0}', { 0: item.name })"
          :data-material="item.artifact_id"
          @click="open(item)"
          @keydown.enter.self.prevent="open(item)"
          @contextmenu="openMenu($event, item)"
        >
          <div
            class="material-thumb"
            :class="{ 'material-thumb--cover': !thumbFor(item) }"
            :data-kind="inferredKind(item.kind, item.name)"
            :data-cover="coverStyle(item.kind, item.name)"
          >
            <img v-if="thumbFor(item)" :src="thumbFor(item)" :alt="item.name" loading="lazy" />
            <div v-if="cssPreviewFor(item)" class="material-css-preview" v-html="cssPreviewFor(item)" />
            <iframe
              v-if="cssExamples[item.artifact_id] || htmlPreviewFor(item)"
              class="material-html-preview"
              :srcdoc="cssExamples[item.artifact_id] || htmlPreviewFor(item)"
              sandbox=""
              tabindex="-1"
              aria-hidden="true"
              loading="lazy"
            />
            <template v-if="!thumbFor(item) && !cssPreviewFor(item) && !cssExamples[item.artifact_id] && !htmlPreviewFor(item)">
              <component :is="kindIcon(item.kind, item.name)" class="material-cover-icon" :size="28" :stroke-width="1.5" aria-hidden="true" />
              <span class="material-cover-ext">{{ coverLabel(item) }}</span>
            </template>
            <span v-if="thumbFor(item) && isVideoArtifact(item)" class="material-thumb-play" aria-hidden="true">
              <Play :size="11" :stroke-width="2.2" />
            </span>
            <span class="library-status material-status" :data-artifact-status="artifactStatus(item)">{{ statusLabel(item) }}</span>
            <button
              class="material-check"
              type="button"
              :aria-label="selectedSet.has(item.artifact_id) ? t('取消选择 {0}', { 0: item.name }) : t('选择 {0}', { 0: item.name })"
              :aria-pressed="selectedSet.has(item.artifact_id)"
              :data-material-check="item.artifact_id"
              @click.stop="toggleSelected(item.artifact_id)"
            ><Check v-if="selectedSet.has(item.artifact_id)" :size="12" :stroke-width="2.4" aria-hidden="true" /></button>
          </div>
          <button class="card-menu-btn" type="button" :aria-label="t('{0} 的操作', { 0: item.name })" @click.stop="openMenu($event, item)">
            <MoreHorizontal :size="15" :stroke-width="1.8" aria-hidden="true" />
          </button>
          <div class="material-meta-row" data-material-meta>
            <button
              v-for="tag in item.tags ?? []"
              :key="tag"
              type="button"
              class="material-tag"
              :title="t('去掉标签 {0}', { 0: tag })"
              @click.stop="toggleTag(item, tag)"
            >{{ tag }}</button>
            <!-- user:“确保视觉、功能和交互不退化”+(操作卡片内标签时不触发文件打开)。 -->
            <span class="material-tag-entry" @click.stop>
              <input
                :value="tagDraftFor(item)"
                class="material-tag-input"
                role="combobox"
                aria-autocomplete="list"
                :aria-expanded="tagSuggestionsOpen(item)"
                :aria-controls="tagSuggestionsOpen(item) ? tagListId(item) : undefined"
                :aria-activedescendant="tagSuggestionsOpen(item) && tagSuggestionIndex >= 0 && tagSuggestionIndex < suggestionsFor(item).length ? `${tagListId(item)}-${tagSuggestionIndex}` : undefined"
                type="text"
                :placeholder="t('+ 标签')"
                :aria-label="t('给 {0} 加标签', { 0: item.name })"
                :data-material-tag-input="item.artifact_id"
                @input="setTagDraft(item, ($event.target as HTMLInputElement).value)"
                @keydown.enter.stop.prevent="commitSelectedTag(item)"
                @keydown.down="moveTagSuggestion($event, item, 1)"
                @keydown.up="moveTagSuggestion($event, item, -1)"
                @keydown.esc="dismissTagSuggestions($event, item)"
                @keydown.space.stop.prevent="commitTag(item)"
                @focus="focusTagEditor(item)"
                @blur="blurTagEditor(item)"
              />
              <!-- user:“输入后空格或者回车自动生成新tag，支持补全”+(前缀补全，点一条直接落成标签) -->
              <span v-if="tagSuggestionsOpen(item)" :id="tagListId(item)" class="material-tag-suggest" role="listbox" :aria-label="t('标签建议')">
                <button
                  v-for="(suggestion, index) in suggestionsFor(item)"
                  :key="suggestion"
                  type="button"
                  role="option"
                  tabindex="-1"
                  :id="`${tagListId(item)}-${index}`"
                  :aria-selected="index === tagSuggestionIndex"
                  :class="{ active: index === tagSuggestionIndex }"
                  :data-material-tag-suggest="suggestion"
                  @mousedown.prevent="commitTag(item, suggestion)"
                >{{ suggestion }}</button>
              </span>
            </span>
            <span class="material-rating" role="group" :aria-label="t('评分')">
              <button
                v-for="score in 5"
                :key="score"
                type="button"
                class="material-rating-star"
                :class="{ 'is-on': (item.rating ?? 0) >= score }"
                :aria-label="t('{0} 分', { 0: score })"
                @click.stop="setRating(item, score)"
              >★</button>
            </span>
          </div>
          <h4 class="material-name" :title="displayPath(item) || item.name">{{ item.name }}</h4>
          <p class="material-meta">
            <button
              v-if="item.favorite"
              class="material-star"
              type="button"
              :aria-label="t('取消收藏')"
              data-material-star
              @click.stop="setFavorite(item, false)"
            ><Star :size="12" :stroke-width="1.8" aria-hidden="true" /></button>
            <span>{{ t("修改于") }}{{ shortDate(item.updated_at) }}</span>
            <span v-if="projectName(item)" class="material-project" data-material-project>{{ projectName(item) }}</span>
            <span v-if="item.usage_count" class="material-used" data-material-used>{{ t("用过 {0} 次", { 0: item.usage_count }) }}</span>
            <button v-if="item.usage?.entry || item.used_in?.length" type="button" class="library-button" data-material-usage-open @click.stop="openUsage(item, $event)">{{ t("用法") }}</button>
          </p>
        </article>
      </div>

      <ul v-else-if="visible.length" class="library-items" role="list" data-materials-drag-surface
        @pointerdown="onDragPointerDown"
        @pointermove="onDragPointerMove"
        @pointerup="onDragPointerUp"
        @pointercancel="onDragPointerUp"
      >
        <li v-for="item in visible" :key="item.artifact_id">
          <div
            class="library-row"
            role="button"
            tabindex="0"
            :data-material="item.artifact_id"
            @click="open(item)"
            @keydown.enter.self.prevent="open(item)"
            @contextmenu="openMenu($event, item)"
          >
            <div class="library-item-top">
              <span class="library-item-title">{{ item.name }}</span>
              <Star v-if="item.favorite" :size="12" :stroke-width="1.8" :aria-label="t('已收藏')" class="plan-card-star" />
              <span class="library-status" :data-artifact-status="artifactStatus(item)">{{ statusLabel(item) }}</span>
            </div>
            <div class="library-item-bottom">
              <span v-if="projectName(item)" class="material-project">{{ projectName(item) }}</span>
              <span class="library-item-summary">{{ kindLabel(item.kind, item.name) }} · {{ roleLabel(item.role) }}</span>
              <span class="library-item-time">{{ t("修改于") }}{{ shortDate(item.updated_at) }}</span>
            </div>
            <button class="card-menu-btn" type="button" :aria-label="t('{0} 的操作', { 0: item.name })" @click.stop="openMenu($event, item)">
              <MoreHorizontal :size="15" :stroke-width="1.8" aria-hidden="true" />
            </button>
          </div>
        </li>
      </ul>

      <!-- 选中若干件时的批量动作 -->
      <div v-if="selectedSet.size" class="materials-selection" data-materials-selection>
        <span>{{ t("已选") }}{{ selectedSet.size }}{{ t("项") }}</span>
        <button class="library-button" type="button" @click="clearSelection">{{ t("取消") }}</button>
        <button class="library-button" type="button" :disabled="compareItems.length < 2" data-materials-compare-open @click="openCompare">{{ t("并排对比") }}</button>
        <button class="library-button" type="button" data-materials-favorite-selected @click="favoriteSelected(true)">{{ t("收藏") }}</button>
        <button class="library-button" type="button" @click="favoriteSelected(false)">{{ t("取消收藏") }}</button>
        <button class="library-button library-button--danger" type="button" data-materials-remove-selected @click="pendingRemove = selectedItems">{{ t("移除") }}</button>
      </div>
    </template>

    <!-- user:“那你就去完成”+(用户能从条目查看实际用法和记录的使用位置)。 -->
    <Teleport to="body">
      <div v-if="usageItem" class="compare-dimmer" @click.self="closeUsage" @keydown.esc.stop.prevent="closeUsage">
        <section class="compare-panel" role="dialog" aria-modal="true" :aria-label="usageItem.name" data-material-usage-details>
          <header class="compare-head">
            <h3 class="compare-title">{{ usageItem.name }}</h3>
            <button ref="usageCloseButton" class="library-button" type="button" @click="closeUsage" @keydown.tab.prevent>{{ t("关闭") }}</button>
          </header>
          <div class="compare-meta">
            <p v-if="usageItem.usage?.entry"><code>{{ usageItem.usage.entry }}</code></p>
            <p v-if="usageItem.usage?.requires">{{ usageItem.usage.requires }}</p>
            <pre v-if="usageItem.usage?.example"><code>{{ usageItem.usage.example }}</code></pre>
            <ul v-if="usageItem.used_in?.length" :aria-label="t('使用记录')">
              <li v-for="(entry, index) in usageItem.used_in" :key="index">
                <time v-if="entry.at" :datetime="entry.at">{{ shortDate(entry.at) }}</time> {{ entry.where }}
              </li>
            </ul>
          </div>
        </section>
      </div>
    </Teleport>

    <!-- user:“人只做观测和选用”+(挑素材时把候选并排摆开，比一张一张点开快) -->
    <Teleport to="body">
    <Transition name="library-dialog">
      <div v-if="comparing" class="compare-dimmer" @click.self="comparing = false">
        <div class="compare-panel" role="dialog" aria-modal="true" :aria-label="t('并排对比')" data-materials-compare>
          <header class="compare-head">
            <h3 class="compare-title">{{ t("并排对比") }}</h3>
            <span class="compare-count">{{ compareItems.length }}</span>
            <button class="library-button" type="button" data-materials-compare-close @click="comparing = false">{{ t("关闭") }}</button>
          </header>
          <div class="compare-grid" :style="{ '--compare-columns': String(Math.min(compareItems.length, 4)) }">
            <figure v-for="item in compareItems" :key="item.artifact_id" class="compare-cell" :data-compare-item="item.artifact_id">
              <div
                class="compare-stage"
                :data-kind="inferredKind(item.kind, item.name)"
                :data-cover="coverStyle(item.kind, item.name)"
              >
                <img v-if="thumbFor(item)" :src="thumbFor(item)" :alt="item.name" />
                <div v-if="cssPreviewFor(item)" class="material-css-preview" v-html="cssPreviewFor(item)" />
                <iframe
                  v-if="cssExamples[item.artifact_id] || htmlPreviewFor(item)"
                  class="material-html-preview"
                  :srcdoc="cssExamples[item.artifact_id] || htmlPreviewFor(item)"
                  sandbox=""
                  tabindex="-1"
                  aria-hidden="true"
                />
                <span v-if="!thumbFor(item) && !cssPreviewFor(item) && !cssExamples[item.artifact_id] && !htmlPreviewFor(item)" class="compare-cover">
                  <component :is="kindIcon(item.kind, item.name)" :size="26" :stroke-width="1.5" aria-hidden="true" />
                  <span class="compare-cover-ext">{{ coverLabel(item) }}</span>
                </span>
              </div>
              <figcaption class="compare-meta">
                <h4 class="compare-name" :title="item.name">{{ item.name }}</h4>
                <p class="compare-rating" :aria-label="t('{0} 分', { 0: item.rating ?? 0 })">
                  <span v-for="score in 5" :key="score" :class="{ 'is-on': (item.rating ?? 0) >= score }">★</span>
                </p>
                <p v-if="(item.tags ?? []).length" class="compare-tags">{{ (item.tags ?? []).join(" · ") }}</p>
                <p v-if="item.usage?.entry" class="compare-entry"><code>{{ item.usage.entry }}</code></p>
                <p v-if="item.usage?.requires" class="compare-requires">{{ item.usage.requires }}</p>
                <p class="compare-used">{{ item.usage_count ? t("用过 {0} 次", { 0: item.usage_count }) : t("还没被用过") }}</p>
              </figcaption>
            </figure>
          </div>
        </div>
      </div>
    </Transition>
    </Teleport>

    <!-- ── 移除确认：只改资料库状态，不删文件（沿用成果库既有语义） ── -->
    <LibraryConfirmDialog :open="Boolean(pendingRemove)" :title="t('从资料库移除')" :aria-label="t('确认移除')" :confirm-label="t('移除')" :confirm-attrs="{ 'data-materials-confirm-remove': '' }" data-materials-confirm @cancel="pendingRemove = null" @confirm="confirmRemove">
      {{ t("将移除此处的") }}{{ pendingRemove?.length ?? 0 }}{{ t("项；文件本身不会被删除。") }}
    </LibraryConfirmDialog>

    <CoreConfirmDialog
      :open="Boolean(pendingFolderName)"
      :title="t('归到文件夹')"
      input
      :input-value="folderNameDraft"
      :input-placeholder="t('文件夹名')"
      @cancel="pendingFolderName = null"
      @update:input-value="folderNameDraft = $event"
      @confirm="confirmFolderName"
    />
    <!-- user:“文件树、资料库、预览器里对文件加「发送到设备」”+(资料库这一份入口：
         设备清单贴在点击处，选中即开始传输；点空白处收起)。 -->
    <div v-if="sendTarget" class="materials-send-layer" data-materials-send @click="sendTarget = null">
      <SendToDeviceMenu
        class="materials-send-menu"
        :style="sendStyle"
        :path="sendTarget.path"
        :name="sendTarget.name"
        :size="sendTarget.size"
        @sent="onSent"
        @close="sendTarget = null"
      />
    </div>

    <p v-if="sendNotice" class="full-area-note" role="status" data-materials-send-notice><SundayStatusMark kind="notice" :size="18" />
      {{ sendNotice }}<button class="library-link" type="button" @click="sendNotice = ''">{{ t("知道了") }}</button>
    </p>
  </section>

</template>

<script setup lang="ts">
import ErrorFeedback from '@/components/ErrorFeedback.vue'
import SundayStatusMark from '@/components/SundayStatusMark.vue'
import { t } from '@/i18n/index.ts'
import LibraryViewToggle from '@/components/LibraryViewToggle.vue'
import UiSelect from '@/components/UiSelect.vue'
import LibrarySearchField from '@/components/LibrarySearchField.vue'
import SendToDeviceMenu from '@/components/SendToDeviceMenu.vue'

/**
 * MaterialsView — 资料库的「资料」分区：项目里进出的文件（用户 / 中间产物 / 产物）。
 *
 * 版式对标 ChatGPT 的资料库：大标题 + 右侧一整条工具、药丸筛选页签、卡片墙
 * （预览图、文件名、修改时间、⋯ 菜单、悬停勾选）、一句占用实话。预览图有字节
 * 就取字节——图片直接当图，视频解出首帧当图；取不到就自绘一张带类型色的封面
 * （见 material-cover），不再一律是一枚灰图标。
 * 取数与推导全部来自 artifacts/model.ts 与右栏成果库同一份判断，不另立一套。
 */
import { computed, nextTick, onMounted, onUnmounted, onUpdated, ref, useId, watch } from 'vue'
import {
  ArrowDownWideNarrow,
  Check,
  Folder,
  MoreHorizontal,
  Play,
  Plus,
  Star
} from 'lucide-vue-next'
import type { ProjectArtifact } from '@/types.ts'
import { buildSpecimens, collectRules } from '@/library/style-assets.ts'
import '@/library/style-runtime.ts'
import CoreConfirmDialog from '@/components/CoreConfirmDialog.vue'
import LibraryConfirmDialog from '@/components/LibraryConfirmDialog.vue'
import type { LamToolsTransport, TransportHttpResponse } from '@/transport/index.ts'
import { useOptionalWorkspace } from '@/workspace/context'
import { openFileInSplit } from '@/split/openFile'
import { openInLightbox, previewLightboxAvailable } from '@/preview/usePreviewLightbox'
import { filePreviewTarget } from '@/preview/target'
import { copyText } from '@/helpers/clipboard.ts'
import { useLibraryZoom } from '@/composables/useLibraryZoom.ts'
import { openContextMenu, type ContextMenuEntry } from '@/components/context-menu/index.ts'
import type { ContextMenuGroupMeta } from '@/components/context-menu/types.ts'
import {
  absoluteArtifactPath,
  artifactHttpPath,
  artifactStatus,
  coverStyle,
  fetchArtifactRows,
  fileExtension,
  folderName,
  folderOf,
  folderParent,
  inferredKind,
  isArtifactSignal,
  isThumbnailable,
  isVideoArtifact,
  kindIcon,
  kindLabel,
  mediaGroup,
  normalizeArtifact,
  roleLabel,
  statusLabel,
} from '@/artifacts/model.ts'

// 文件卡右键菜单的语义分组：组头可折叠，折叠状态按这两个稳定 id 记忆。
const MATERIALS_FILE_GROUP: ContextMenuGroupMeta = { id: 'materials.file', get label() { return t("文件") } }
const MATERIALS_ORGANIZE_GROUP: ContextMenuGroupMeta = { id: 'materials.organize', get label() { return t("整理") } }

const props = defineProps<{
  hideHeading?: boolean
  projectId?: string | null
  transport?: LamToolsTransport
  requestRpc: (method: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>
  /** 项目工作根：把 workspace:// 引用展开成磁盘上的绝对路径再给人看。 */
  workRoot?: string | null
  /** 最近一次工作台事件；成果相关的事件会触发一次安静刷新。 */
  artifactSignal?: unknown
  /** 上传文件到当前这一层（宿主负责选文件与传字节）。 */
  uploadFiles?: (folder: string) => Promise<void>
  /** user:“交互测试”+(展厅可接管复制，正常应用继续使用系统剪贴板)。 */
  copyPath?: (path: string) => Promise<void>
  /** 全部项目（id/name）：库默认跨项目展示，项目只作为筛选与归属标签。 */
  projects?: Array<{ id: string; name: string }>
  /** 宿主提供的“打开这个项目文件”：整版资料库会顺手收起自己并亮出分屏。 */
  openProjectFile?: (path: string, scope: { workRoot: string; projectId?: string }) => void | Promise<void>
}>()

const TABS = [
  { id: 'all', get label() { return t("全部") } },
  { id: 'image', get label() { return t("图片") } },
  { id: 'document', get label() { return t("文档") } },
  { id: 'spreadsheet', get label() { return t("表格") } },
  { id: 'media', get label() { return t("音视频") } },
  { id: 'favorite', get label() { return t("收藏") } },
  { id: 'folders', get label() { return t("文件夹") } },
] as const
type TabId = (typeof TABS)[number]['id']

/** 宿主给了项目清单就进入全局库：默认全部项目；文件夹页签要选中项目后才出现。 */
const projectOptions = computed(() => props.projects ?? [])
const projectMenuOptions = computed(() => [
  { value: '', label: t('全部项目') },
  ...projectOptions.value.map(project => ({ value: project.id, label: project.name })),
])
const projectFilter = ref('')
const scopedProjectId = computed(() => projectFilter.value || (projectOptions.value.length ? '' : (props.projectId ?? '')))
const tabs = computed(() => (projectOptions.value.length && !projectFilter.value)
  ? TABS.filter(tab => tab.id !== 'folders')
  : TABS)

const items = ref<ProjectArtifact[]>([])
/** 选中的标签；空串 = 不筛。 */
const activeTag = ref('')
const minRating = ref('0')
const ratingOptions = computed(() => [
  { value: '0', label: t('全部星级') },
  ...Array.from({ length: 5 }, (_, i) => ({ value: String(i + 1), label: '≥ ' + (i + 1) + ' ★' })),
])
/** 样式表的预览结果，按条目缓存，避免重复解析。 */
const cssPreviews = ref<Record<string, string>>({})
const cssExamples = ref<Record<string, string>>({})
/** 正在输入标签的那张卡，用来决定补全要不要露出来。 */
// user:“确保视觉、功能和交互不退化”+(补全焦点留在输入框，方向键选择并允许 Escape 收起)。
const tagListPrefix = `material-tags-${useId()}`
const focusedTagId = ref('')
const tagSuggestionIndex = ref(-1)
const tagSuggestionsDismissed = ref(false)
const tagDrafts = ref<Record<string, string>>({})
/** HTML 素材的原文，卡片里用 iframe 直接渲染它自己。 */
const htmlPreviews = ref<Record<string, string>>({})
const loading = ref(false)
const error = ref('')
const stats = ref<{ count: number; bytes: number } | null>(null)
const query = ref('')
const activeTab = ref<TabId>('all')
const view = ref<'grid' | 'list'>('grid')
const sort = ref<'updated' | 'name' | 'rating'>('updated')
const openFolder = ref('')
const selectedSet = ref<Set<string>>(new Set())
const pendingRemove = ref<ProjectArtifact[] | null>(null)
const uploading = ref(false)
const thumbs = ref<Map<string, string>>(new Map())
const actionError = ref('')
/**
 * 「发送到设备」的当前目标与落点。
 *
 * user:“文件树、资料库、预览器里对文件加「发送到设备」”+(资料库这一份入口：卡片菜单里
 * 选中文件后才出现设备清单，不选文件时不占位置)。
 */
const sendTarget = ref<{ path: string; name: string; size: number } | null>(null)
const sendStyle = ref<Record<string, string>>({})
const sendNotice = ref('')
/** 正在转换的条目 id；转换有 IO，重复点会写第二份产物。 */
const convertingId = ref('')
let fetchRevision = 0
/** Monotonic request token; invalidated previews cannot publish late results. */
let previewSequence = 0

/* ---- 卡片墙缩放：Ctrl+滚轮增减，资料与方案共用一档 ---- */
const { zoom, onZoomWheel } = useLibraryZoom()

const sortLabel = computed(() => sort.value === 'updated' ? t("按修改时间（新到旧）")
  : sort.value === 'name' ? t("按名称") : t("按星级（高到低）"))

function toggleSort(): void {
  sort.value = sort.value === 'updated' ? 'name' : sort.value === 'name' ? 'rating' : 'updated'
}

/* ---- 取数 ---- */
async function reload(): Promise<void> {
  if (!paneVisible.value) {
    // 分屏隐藏时不取数：重新出现时再补这一次，别在后台空转。
    pendingReload = true
    return
  }
  const projectId = scopedProjectId.value
  // user:“库本身的全局与项目划分也仅是一个文件划分”+(没有选中项目时列全部项目的资料，
  // 不再因为当前项目为空就把整个库显示成空的)。
  const scope = projectId ? { project_id: projectId } : { all_projects: true }
  const revision = ++fetchRevision
  loading.value = true
  error.value = ''
  stats.value = null
  try {
    const listed = await fetchArtifactRows(
      props.requestRpc, { ...scope, include_deleted: false }, () => revision === fetchRevision,
    )
    if (revision !== fetchRevision) return
    const nextItems = listed
      .map(normalizeArtifact)
      .filter((item): item is ProjectArtifact => item !== null)
    invalidateChangedPreviews(nextItems)
    items.value = nextItems
    if (openFolder.value && !folderExists(openFolder.value)) openFolder.value = ''
    void nextTick(observeCards)
    // 占用统计要逐个看磁盘大小：先让文件出现，数字稍后补上，别让它挡住整面墙。
    void loadStats(scope, revision)
  } catch (cause) {
    if (revision !== fetchRevision) return
    error.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    if (revision === fetchRevision) loading.value = false
  }
}

/** 占用统计单独跑：列表先出来，条数与字节数到了再更新那一行。 */
async function loadStats(scope: Record<string, unknown>, revision: number): Promise<void> {
  try {
    const counted = await props.requestRpc('artifact.stats', scope)
    if (revision !== fetchRevision) return
    const total = counted as { count?: number; bytes?: number }
    stats.value = { count: Number(total.count || 0), bytes: Number(total.bytes || 0) }
  } catch {
    if (revision !== fetchRevision) return
    stats.value = null
  }
}

/* ---- 缩略图：滚到眼前才取；并发受限，卸载时全部释放 ---- */
const THUMB_CONCURRENCY = 3
const rootEl = ref<HTMLElement | null>(null)
type PreviewJob = { item: ProjectArtifact; card?: HTMLElement }
const thumbQueue = new Map<string, PreviewJob>()
/** 同一范围内每张封面只请求一次，包括取不到而回退自绘封面的。 */
const startedPreviews = new Map<string, number>()
let thumbObserver: IntersectionObserver | null = null
const observedCards = new Set<HTMLElement>()
// 请求结束才归还额度，切换项目只让旧结果失效，不是假装请求已取消。
let activePreviews = 0
// user:“当库这种资源消耗极大的页面分屏哪怕处于隐藏状态，也在不停的消耗资源”+(分屏用 v-show
// 保活，隐藏的库页仍会跟着成果信号重载；这里用它自己的根节点是否在视口里判断真实可见性)。
const paneVisible = ref(true)
let rootObserver: IntersectionObserver | null = null
let pendingReload = false

async function loadThumb(item: ProjectArtifact, revision: number): Promise<void> {
  const transport = props.transport
  if (!transport) return
  const projectId = projectIdOf(item)
  if (!projectId) return
  const path = artifactHttpPath(projectId, item, { thumb: true })
  if (!path) return
  try {
    const response = await transport.request<{ status: number; headers: Record<string, string>; body: Uint8Array }>({
      kind: 'http', method: 'GET', path, cache: 'no-cache',
    })
    if (startedPreviews.get(item.artifact_id) !== revision) return
    if (response.status < 200 || response.status >= 300) return
    const bytes = Uint8Array.from(response.body)
    commitThumb(item.artifact_id, URL.createObjectURL(new Blob([bytes], {
      type: response.headers['content-type'] || 'image/jpeg',
    })))
  } catch {
    // 取不到缩略图就退回自绘封面，不让它挡住整面墙。
  }
}

// user:“把这个做成按需加载”+(卡片滚进视野才取封面：以前一打开资料库就把整库
// 261 份媒体全部拉一遍，现在只取用户真正看到的那几屏)。
function takeNextPreview(root: HTMLElement): PreviewJob | undefined {
  // 明确点开的对比先取；普通卡片只取仍可见、仍在墙上的。
  if (comparing.value) {
    for (const item of compareItems.value) {
      const job = thumbQueue.get(item.artifact_id)
      if (job) return job
    }
  }
  for (const [id, job] of thumbQueue) {
    if (job.card && root.contains(job.card)) return job
    thumbQueue.delete(id)
  }
}

function pumpThumbs(): void {
  const root = rootEl.value
  if (!root) return
  while (paneVisible.value && thumbQueue.size && activePreviews < THUMB_CONCURRENCY) {
    const job = takeNextPreview(root)
    if (!job) return
    const { item, card } = job
    thumbQueue.delete(item.artifact_id)
    const revision = ++previewSequence
    startedPreviews.set(item.artifact_id, revision)
    if (card) {
      thumbObserver?.unobserve(card)
      observedCards.delete(card)
    }
    activePreviews += 1
    const work = isHtmlPreview(item) ? loadHtmlPreview(item, revision)
      : isCssPreview(item) ? loadCssPreview(item, revision) : loadThumb(item, revision)
    void work.finally(() => {
      activePreviews -= 1
      pumpThumbs()
    })
  }
}

function enqueueThumb(item: ProjectArtifact, card?: HTMLElement): void {
  const id = item.artifact_id
  if (startedPreviews.has(id)) return
  if (!isHtmlPreview(item) && !isCssPreview(item) && !isVideoArtifact(item) && !isThumbnailable(item)) return
  thumbQueue.set(id, { item, card: card ?? thumbQueue.get(id)?.card })
}

function itemForCard(card: HTMLElement): ProjectArtifact | undefined {
  const id = card.dataset.material || ''
  return id ? items.value.find(row => row.artifact_id === id) : undefined
}

function observeCards(): void {
  if (!paneVisible.value) return
  const root = rootEl.value
  if (!root) return
  const cards = Array.from(root.querySelectorAll<HTMLElement>('[data-material]'))
  for (const card of observedCards) {
    if (root.contains(card)) continue
    thumbObserver?.unobserve(card)
    observedCards.delete(card)
  }
  if (!cards.length) return
  if (typeof IntersectionObserver === 'undefined') {
    // 没有观察器的环境（老内核 / 测试）退回依次取：与改造前一致，不会漏封面。
    for (const card of cards) {
      const item = itemForCard(card)
      if (item) enqueueThumb(item, card)
    }
    pumpThumbs()
    return
  }
  if (!thumbObserver) {
    thumbObserver = new IntersectionObserver((entries, observer) => {
      if (!paneVisible.value || observer !== thumbObserver) return
      for (const entry of entries) {
        const card = entry.target as HTMLElement
        if (!root.contains(card)) continue
        if (entry.isIntersecting) {
          const item = itemForCard(card)
          if (item) enqueueThumb(item, card)
        } else {
          const job = thumbQueue.get(card.dataset.material || '')
          if (job?.card === card) job.card = undefined
        }
      }
      pumpThumbs()
    })
  }
  for (const card of cards) {
    if (observedCards.has(card) || startedPreviews.has(card.dataset.material || '')) continue
    observedCards.add(card)
    thumbObserver.observe(card)
  }
}

function commitThumb(artifactId: string, url: string): void {
  const next = new Map(thumbs.value)
  next.set(artifactId, url)
  thumbs.value = next
}

function stopObservingCards(): void {
  thumbObserver?.disconnect()
  thumbObserver = null
  observedCards.clear()
  thumbQueue.clear()
}

// Refresh only changed/removed files, preserving other visible and queued covers.
function previewIdentity(item: ProjectArtifact): string {
  return JSON.stringify([item.updated_at, item.path, item.uri, item.name, item.mime_type,
    item.kind, item.availability, item.missing, item.usage?.example])
}

function invalidateChangedPreviews(nextItems: ProjectArtifact[]): void {
  if (!items.value.length) return
  const nextById = new Map(nextItems.map(item => [item.artifact_id, previewIdentity(item)]))
  const changed = items.value.filter(item => nextById.get(item.artifact_id) !== previewIdentity(item))
  if (!changed.length) return
  const nextThumbs = new Map(thumbs.value)
  const nextHtml = { ...htmlPreviews.value }
  const nextCss = { ...cssPreviews.value }
  const nextExamples = { ...cssExamples.value }
  for (const { artifact_id: id } of changed) {
    startedPreviews.delete(id)
    thumbQueue.delete(id)
    const url = nextThumbs.get(id)
    if (url?.startsWith('blob:')) URL.revokeObjectURL(url)
    nextThumbs.delete(id)
    delete nextHtml[id]
    delete nextCss[id]
    delete nextExamples[id]
  }
  thumbs.value = nextThumbs
  htmlPreviews.value = nextHtml
  cssPreviews.value = nextCss
  cssExamples.value = nextExamples
}

function releaseThumbs(): void {
  htmlPreviews.value = {}
  cssPreviews.value = {}
  cssExamples.value = {}
  startedPreviews.clear()
  stopObservingCards()
  for (const url of thumbs.value.values()) {
    // 视频首帧是 data URL，没有可释放的句柄。
    if (url.startsWith('blob:')) URL.revokeObjectURL(url)
  }
  thumbs.value = new Map()
}

/** 这张卡片此刻的预览图；没有就自绘封面（见 library-surface.css 的 material-cover）。 */
function thumbFor(item: ProjectArtifact): string | undefined {
  return thumbs.value.get(item.artifact_id)
}

/** 封面下缘那条色带上的字：优先扩展名，没有扩展名就用类型名。 */
function coverLabel(item: ProjectArtifact): string {
  return fileExtension(item.name) || kindLabel(item.kind, item.name)
}

onMounted(() => {
  // user:“哪怕处于隐藏状态，也在不停的消耗资源”+(根节点离开视口或整块 display:none 时
  // 暂停取数与封面队列，重新出现时补一次)。
  if (typeof IntersectionObserver !== 'undefined' && rootEl.value) {
    rootObserver = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        const shown = entry.isIntersecting
        if (shown === paneVisible.value) continue
        paneVisible.value = shown
        if (shown) {
          if (pendingReload) { pendingReload = false; void reload() }
          observeCards()
        } else {
          comparing.value = false
          stopObservingCards()
        }
      }
    })
    rootObserver.observe(rootEl.value)
  }
  void reload()
})
// 筛选、换页签、切换视图都会换一批卡片：渲染完再把新卡片交给观察器。
onUpdated(() => { observeCards() })
onUnmounted(() => {
  if (reloadTimer) clearTimeout(reloadTimer)
  rootObserver?.disconnect()
  rootObserver = null
  fetchRevision += 1
  releaseThumbs()
})

function reloadPreviewScope(): void {
  // 取新项目清单前不再观察旧卡片；隐藏期间也作废还在路上的旧列表。
  fetchRevision += 1
  items.value = []
  comparing.value = false
  releaseThumbs()
  void reload()
}

watch(() => props.projectId, () => {
  // 全局库里当前项目只决定上传落到哪里，不改变正在看的范围。
  if (projectOptions.value.length) return
  openFolder.value = ''
  activeTab.value = 'all'
  selectedSet.value = new Set()
  reloadPreviewScope()
})

watch(projectFilter, () => {
  openFolder.value = ''
  if (activeTab.value === 'folders' && !projectFilter.value && projectOptions.value.length) activeTab.value = 'all'
  selectedSet.value = new Set()
  reloadPreviewScope()
})

// 宿主异步给出项目清单：从单项目口径切到全局库，并重新取数。
watch(() => props.projects, () => {
  openFolder.value = ''
  if (activeTab.value === 'folders' && projectOptions.value.length && !projectFilter.value) activeTab.value = 'all'
  selectedSet.value = new Set()
  reloadPreviewScope()
})

/** 成果信号的合并定时器：一轮对话里连续产出多个成果时只重载一次。 */
let reloadTimer: ReturnType<typeof setTimeout> | null = null
watch(() => props.artifactSignal, (signal) => {
  if (!isArtifactSignal(signal)) return
  // user:“桌面端出字卡卡的”+(每写一份成果就重建整面墙，会把正在流式输出的
  // 回复挤在后面；信号合并到静默 400ms 之后再取一次)。
  if (reloadTimer) clearTimeout(reloadTimer)
  reloadTimer = setTimeout(() => {
    reloadTimer = null
    void reload()
  }, 400)
}, { deep: true })

/* ---- 筛选与排序 ---- */
const folders = computed(() => {
  const names = new Set<string>()
  for (const item of items.value) {
    const folder = folderOf(item)
    if (!folder) continue
    for (let index = 1; index <= folder.split('/').length; index += 1) {
      names.add(folder.split('/').slice(0, index).join('/'))
    }
  }
  return [...names].sort((left, right) => left.localeCompare(right))
})

const childFolders = computed(() => folders.value
  .filter(path => folderParent(path) === openFolder.value)
  .map(path => ({
    path,
    name: folderName(path),
    // Count only this layer's own files, exactly like the listing behind the
    // card: nested entries belong to the child layer's own card, and folding
    // them in here promises more files than opening the folder can show.
    count: items.value.filter(item => folderOf(item) === path).length,
  })))

const folderTrail = computed(() => {
  const parts = openFolder.value ? openFolder.value.split('/') : []
  return parts.map((name, index) => ({ name, dir: parts.slice(0, index + 1).join('/') }))
})

function folderExists(path: string): boolean {
  return folders.value.includes(path)
}

function projectNameById(id: string): string {
  return projectOptions.value.find(project => project.id === id)?.name ?? ''
}

/** 条目的项目归属：全局库里每条资料都带自己的 project_id，操作用它而不是当前项目。 */
function projectIdOf(item: ProjectArtifact): string {
  return String(item.project_id || props.projectId || '')
}

function projectName(item: ProjectArtifact): string {
  return projectNameById(String(item.project_id || ''))
}

function workRootOf(item: ProjectArtifact): string {
  return String(item.work_root || props.workRoot || '')
}

/** 有没有正在生效的筛选（关键词 / 标签 / 非「全部」页签）——空态据此区分“没匹配”与“库是空的”。 */
// user:“支持分组分类打 tag 评分重命名，筛选排序搜索”+(评分是筛选门槛，可与标签、搜索合用，不改变排序)。
const filteringCards = computed(() => Boolean(query.value.trim()) || Boolean(activeTag.value) || minRating.value !== '0')
const hasFilter = computed(() => filteringCards.value
  || (projectOptions.value.length > 0 && Boolean(projectFilter.value))
  || (activeTab.value !== 'all' && activeTab.value !== 'folders'))

const visible = computed(() => {
  const keyword = query.value.trim().toLocaleLowerCase()
  const level = openFolder.value
  let list = items.value.filter(item => {
    if (item.deleted) return false
    const folder = folderOf(item)
    if (level) {
      // 在文件夹里看这一层：直属文件，不穿透到更深的层。
      if (folder !== level) return false
    } else if (activeTab.value === 'folders' && !filteringCards.value) {
      // user:“去找四个库中用户体验最差的点，处理掉”+(在「文件夹」页签搜索时让位给文件结果：
      // 搜索覆盖整个库，而不是只搜根上那几个文件)。
      if (!folder) return false
    }
    return true
  })
  if (minRating.value !== '0') list = list.filter(item => (item.rating ?? 0) >= Number(minRating.value))
  if (activeTag.value) list = list.filter(item => (item.tags ?? []).includes(activeTag.value))
  if (activeTab.value === 'favorite') list = list.filter(item => item.favorite)
  else if (activeTab.value !== 'all' && activeTab.value !== 'folders') {
    list = list.filter(item => mediaGroup(item) === activeTab.value)
  }
  if (keyword) {
    // user:“去找四个库中用户体验最差的点，处理掉”+(标签是主检索键：搜索同时匹配名称、
    // 标签与文件名；否则按标签找不到文件，用户会以为标签功能坏了)。
    list = list.filter(item => [
      item.name,
      item.path,
      item.uri,
      kindLabel(item.kind, item.name),
      roleLabel(item.role),
      ...(item.tags ?? []),
    ].filter(Boolean).join(' ').toLocaleLowerCase().includes(keyword))
  }
  return [...list].sort((left, right) => {
    if (sort.value === 'name') return left.name.localeCompare(right.name)
    // user:“那你就去完成”+(人和 Agent 都能按星级挑素材，同分看最近使用)。
    if (sort.value === 'rating') {
      const rating = (right.rating ?? 0) - (left.rating ?? 0)
      if (rating) return rating
      const used = String(right.last_used_at || '').localeCompare(String(left.last_used_at || ''))
      if (used) return used
    }
    return String(right.updated_at || '').localeCompare(String(left.updated_at || ''))
  })
})

const statsLine = computed(() => {
  // user:“你来做 UI 吧，以易用/美观为第一性，深度重做”+(手机取不到存储统计时仍显示实际文件数量)。
  const count = stats.value?.count ?? items.value.length
  const label = stats.value
    ? t("{0} 个文件 · {1}", { 0: count, 1: formatBytes(stats.value.bytes) })
    : t("{0} 个文件", { 0: count })
  // 没有项目清单时保持单项目口径（展厅/旧调用）；有清单就说明当前看的是哪个范围。
  if (!projectOptions.value.length) return count ? label : t("资料库还是空的")
  if (!count) return projectFilter.value ? t("这个项目还没有资料") : t("资料库还是空的")
  return `${projectFilter.value ? projectNameById(projectFilter.value) : t("全部项目")} · ${label}`
})

const emptyTitle = computed(() => {
  if (openFolder.value) return t("这一层还没有文件")
  if (projectOptions.value.length && projectFilter.value) return t("这个项目还没有资料")
  return t("资料库还是空的")
})

function formatBytes(bytes: number): string {
  if (!bytes || bytes < 0) return '0 B'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`
  return `${(bytes / 1024 / 1024 / 1024).toFixed(2)} GB`
}

function shortDate(value?: string): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const pad = (n: number): string => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/* ---- 导航与动作 ---- */
/** 全项目标签的词频，按热度排；补全和筛选条都从这一份派生。 */
const tagCounts = computed(() => {
  const counts = new Map<string, number>()
  for (const item of items.value) for (const tag of item.tags ?? []) counts.set(tag, (counts.get(tag) ?? 0) + 1)
  return [...counts.entries()].sort((left, right) => right[1] - left[1] || left[0].localeCompare(right[0]))
})

/** 补全要看得到所有已有的标签，包括只出现过一次的。 */
const tagPool = computed(() => tagCounts.value.map(([tag]) => tag))

/**
 * 筛选条按热度列前 18 个标签；只出现一次的也列出来——它既然在卡片上，就应当能从顶部点选。
 * 标签超过 18 个时，单次标签自然被更常用的挤出去。
 */
const allTags = computed(() => tagCounts.value.slice(0, 18).map(([tag]) => tag))

/** HTML 素材：它本身就是一份可渲染的页面，卡片里直接嵌进去。 */
function isHtmlPreview(item: ProjectArtifact): boolean {
  return item.mime_type?.split(';')[0].trim().toLowerCase() === 'text/html'
    || [item.path, item.name].some(value => /\.html?$/i.test(value || ''))
}

function isCssPreview(item: ProjectArtifact): boolean {
  return item.mime_type === 'text/css' || fileExtension(item.path || item.name).toLowerCase() === 'css'
}

// user:“收集的前端样式渲染出来展示”+(渲染只读缓存，进入视野或主动打开对比才读原文件)。
function htmlPreviewFor(item: ProjectArtifact): string {
  return htmlPreviews.value[item.artifact_id] ?? ''
}

async function loadHtmlPreview(item: ProjectArtifact, revision: number): Promise<void> {
  try {
    const result = await props.requestRpc('artifact.text', { artifact_id: item.artifact_id })
    const text = String(result.text ?? '')
    if (text && startedPreviews.get(item.artifact_id) === revision) htmlPreviews.value = { ...htmlPreviews.value, [item.artifact_id]: text }
  } catch {
    // 读不到就保持原封面。
  }
}

/** 样式表的缩略图：解析它的规则，渲染两三段真实片段。 */
function cssPreviewFor(item: ProjectArtifact): string {
  return cssPreviews.value[item.artifact_id] || ''
}

async function loadCssPreview(item: ProjectArtifact, revision: number): Promise<void> {
  try {
    const result = await props.requestRpc('artifact.text', { artifact_id: item.artifact_id })
    const text = String(result.text ?? '')
    if (!text || startedPreviews.get(item.artifact_id) !== revision) return
    // user:“以易用和美观为第一性，同时保障性能”+(有用法示例的 CSS 直接用原文件渲染，进入视野才获取)。
    const example = item.usage?.example?.trim()
    if (example?.startsWith('<')) {
      const theme = window.getComputedStyle(rootEl.value || document.documentElement)
      const names = new Set(['--theme-main-solid', '--theme-main-text', '--font-sans',
        ...Array.from(text.matchAll(/var\((--[\w-]+)/g), match => match[1])])
      const tokens = [...names].map(name => `${name}:${theme.getPropertyValue(name).trim()}`).join(';')
      const styles = text.replace(/<\/style/gi, '<\\/style')
      cssExamples.value = { ...cssExamples.value, [item.artifact_id]: `<!doctype html><meta charset="utf-8">
        <style>:root{${tokens}}body{margin:0;min-height:100vh;display:grid;place-items:center;
        color:var(--theme-main-text);font:14px var(--font-sans,system-ui);background:var(--theme-main-solid);
        background-image:repeating-linear-gradient(135deg,transparent 0 12px,color-mix(in srgb,var(--theme-main-text) 12%,transparent) 12px 13px)}
        body>*{position:relative;max-width:90%}${styles}</style>${example}` }
      return
    }
    const specimens = buildSpecimens(collectRules(text), 3)
    const html = specimens.map(entry => `<div class="style-specimen-item">${entry.html}</div>`).join('')
    cssPreviews.value = { ...cssPreviews.value, [item.artifact_id]: html }
  } catch {
    // 读不到就保持原来的封面，不额外报错。
  }
}

async function setRating(item: ProjectArtifact, score: number): Promise<void> {
  const next = (item.rating ?? 0) === score ? 0 : score
  await patch(item, 'artifact.rating', { rating: next })
}

function tagDraftFor(item: ProjectArtifact): string {
  return tagDrafts.value[item.artifact_id] ?? ''
}

function setTagDraft(item: ProjectArtifact, value: string): void {
  tagDrafts.value = { ...tagDrafts.value, [item.artifact_id]: value }
  tagSuggestionIndex.value = -1
  tagSuggestionsDismissed.value = false
}

/** 补全：全项目已有的标签里，前缀对得上、这张卡上还没有的。 */
function suggestionsFor(item: ProjectArtifact): string[] {
  const draft = tagDraftFor(item).trim().toLowerCase()
  const own = new Set(item.tags ?? [])
  return tagPool.value
    .filter(tag => !own.has(tag) && (!draft || tag.startsWith(draft)))
    .slice(0, 6)
}

function tagListId(item: ProjectArtifact): string { return `${tagListPrefix}-${encodeURIComponent(item.artifact_id)}` }
function tagSuggestionsOpen(item: ProjectArtifact): boolean { return focusedTagId.value === item.artifact_id && !tagSuggestionsDismissed.value && suggestionsFor(item).length > 0 }
function focusTagEditor(item: ProjectArtifact): void { focusedTagId.value = item.artifact_id; tagSuggestionIndex.value = -1; tagSuggestionsDismissed.value = false }
function moveTagSuggestion(event: KeyboardEvent, item: ProjectArtifact, step: number): void {
  if (focusedTagId.value !== item.artifact_id) return
  const suggestions = suggestionsFor(item)
  if (!suggestions.length) return
  event.preventDefault(); tagSuggestionsDismissed.value = false
  tagSuggestionIndex.value = tagSuggestionIndex.value < 0 ? (step > 0 ? 0 : suggestions.length - 1) : (tagSuggestionIndex.value + step + suggestions.length) % suggestions.length
}
function dismissTagSuggestions(event: KeyboardEvent, item: ProjectArtifact): void {
  if (!tagSuggestionsOpen(item)) return
  event.preventDefault(); event.stopPropagation(); tagSuggestionsDismissed.value = true; tagSuggestionIndex.value = -1
}
function commitSelectedTag(item: ProjectArtifact): void {
  const suggestion = tagSuggestionsOpen(item) && tagSuggestionIndex.value >= 0 ? suggestionsFor(item)[tagSuggestionIndex.value] : undefined
  void commitTag(item, suggestion)
}

/** 回车、空格、点补全都走这里：规范成小写，已有的忽略，空串不落。 */
async function commitTag(item: ProjectArtifact, preset?: string): Promise<void> {
  const raw = (preset ?? tagDraftFor(item)).trim().toLowerCase()
  if (!raw) return
  const current = item.tags ?? []
  setTagDraft(item, '')
  if (current.includes(raw)) return
  await patch(item, 'artifact.tags', { tags: [...current, raw] })
}

/** 失焦时把手里的词落成标签，别让人以为白输了。 */
function blurTagEditor(item: ProjectArtifact): void {
  const draft = tagDraftFor(item)
  focusedTagId.value = ''
  tagSuggestionIndex.value = -1
  tagSuggestionsDismissed.value = false
  if (draft.trim()) void commitTag(item)
}

async function toggleTag(item: ProjectArtifact, tag: string): Promise<void> {
  const current = item.tags ?? []
  const next = current.includes(tag) ? current.filter(entry => entry !== tag) : [...current, tag]
  await patch(item, 'artifact.tags', { tags: next })
}

function selectTab(tab: TabId): void {
  // 全局库里归档文件夹属于某个项目：先选项目，再进它的归档。
  if (tab === 'folders' && projectOptions.value.length && !projectFilter.value) return
  activeTab.value = tab
  if (tab !== 'folders') openFolder.value = ''
}

/** 筛选没命中时的出口：清掉关键词、标签与类型页签，回到全部资料（留在当前文件夹）。 */
function clearFilters(): void {
  query.value = ''
  activeTag.value = ''
  minRating.value = '0'
  activeTab.value = 'all'
  if (projectOptions.value.length) projectFilter.value = ''
}

function goToFolder(dir: string): void {
  openFolder.value = dir
  activeTab.value = 'folders'
}

function open(item: ProjectArtifact): void {
  // 拖选松手那一刻浏览器还会补一次 click，这里吞掉它，免得拖完顺手把文件打开了。
  if (suppressClickOnce) {
    suppressClickOnce = false
    return
  }
  void openDefault(item)
}

const splitWorkspace = useOptionalWorkspace()

/**
 * user:“默认打开也跟文本文件一样 用分屏预览打开”+
 * (资料库点击先按类型进分屏，分屏用不了才交给系统默认应用)。
 */
async function openDefault(item: ProjectArtifact): Promise<void> {
  // user:“点产物，出现分屏是直接把 agent 区给占了”+(整版资料库点开文件要先收起自己、
  // 再让分屏出现在右边；这段收口只有宿主知道，所以优先走宿主给的回调)。
  if (props.openProjectFile) {
    const actual = await resolveActualPath(item)
    if (actual) {
      await props.openProjectFile(actual, {
        workRoot: workRootOf(item),
        ...(projectIdOf(item) ? { projectId: projectIdOf(item) } : {}),
      })
      return
    }
  }
  if (await openInSplit(item)) return
  await openWithSystem(item)
}

/**
 * 条目的真实磁盘路径：工作区文件直接展开，上传原件先向附件通道换路径。
 *
 * user:“在资料库条目上补：预览、转换、用默认应用打开”+
 * (三个动作都要落在同一个真实文件上，所以路径解析只写这一处，不让三份各猜一遍。)
 */
async function resolveActualPath(item: ProjectArtifact): Promise<string> {
  const reference = item.path || item.uri || ''
  if (!reference) return ''
  try {
    if (!reference.startsWith('attachment://')) return absoluteArtifactPath(item, workRootOf(item))
    const attachmentId = reference.slice('attachment://'.length)
    const response = await props.transport?.request<TransportHttpResponse>({
      kind: 'http', method: 'GET', path: `/attachments/${encodeURIComponent(attachmentId)}/preview`,
    })
    if (!response || response.status !== 200) return ''
    const meta = JSON.parse(new TextDecoder().decode(response.body))
    return typeof meta.path === 'string' ? meta.path : ''
  } catch { return '' }
}

/** 附件先换取磁盘真实路径，工作区文件直接展开；拿不到路径就交给原通道。 */
async function openInSplit(item: ProjectArtifact): Promise<boolean> {
  if (!splitWorkspace) return false
  const actual = await resolveActualPath(item)
  if (!actual) return false
  try {
    return Boolean(openFileInSplit(splitWorkspace, actual, { workRoot: workRootOf(item), projectId: projectIdOf(item) || undefined }))
  } catch { return false }
}

/**
 * user:“预览（走统一链路）”+
 * (灯箱就是那条统一链路：同一个 resolve 三态决定能看什么、看不了时说什么；
 * 这里不判断扩展名，也不自己找渲染器。)
 */
async function previewItem(item: ProjectArtifact): Promise<void> {
  actionError.value = ''
  const actual = await resolveActualPath(item)
  if (!actual) { actionError.value = '拿不到这个文件的真实路径，无法预览'; return }
  if (!previewLightboxAvailable()) { actionError.value = '预览器还没就绪，稍后再试'; return }
  openInLightbox(filePreviewTarget(actual, { workRoot: workRootOf(item), projectId: projectIdOf(item) || undefined }))
}

/** 后端失败时尽量把它那句人话取出来，取不到再退回可读的兜底。 */
function failureDetail(payload: Uint8Array, fallback: string): string {
  try {
    const parsed = JSON.parse(new TextDecoder().decode(payload))
    return typeof parsed.detail === 'string' ? parsed.detail : fallback
  } catch { return fallback }
}

/**
 * user:“转换（复用现有 document_normalize.py 的 docx/pdf/xlsx → Markdown）”+
 * (转换是一个完整动作：后端写进「转换/」并登记成条目，成功后就地刷新这面墙；
 * 失败把原因放在就近的错误行上，不允许点了没反应。)
 */
async function convertItem(item: ProjectArtifact): Promise<void> {
  actionError.value = ''
  const actual = await resolveActualPath(item)
  if (!actual) { actionError.value = '拿不到这个文件的真实路径，无法转换'; return }
  if (!props.transport) { actionError.value = '转换需要在桌面应用中使用'; return }
  convertingId.value = item.artifact_id
  try {
    const response = await props.transport.request<{ status: number; body: Uint8Array }>({
      kind: 'http', method: 'POST', path: '/files/convert',
      headers: { 'Content-Type': 'application/json' },
      body: new TextEncoder().encode(JSON.stringify({
        path: actual,
        work_root: workRootOf(item),
        project_id: projectIdOf(item),
      })),
    })
    if (response.status < 200 || response.status >= 300) throw new Error(failureDetail(response.body, '转换失败'))
    await reload()
  } catch (cause) {
    actionError.value = cause instanceof Error ? cause.message : '转换失败'
  } finally {
    convertingId.value = ''
  }
}

/** 引用给人看的形态：workspace:// 展开成磁盘绝对路径，其余原样。 */
function displayPath(item: ProjectArtifact): string {
  return absoluteArtifactPath(item, workRootOf(item))
}

/**
 * 打开文件 = 交给系统默认应用。工作区文件走成果打开通道（文件不在了会明确报错），
 * 上传原件走附件打开通道；两处失败都落在视图的错误行上，不再是无声的失败。
 */
async function openWithSystem(item: ProjectArtifact): Promise<void> {
  actionError.value = ''
  const reference = item.path || item.uri || ''
  try {
    if (reference.startsWith('attachment://')) {
      const attachmentId = reference.slice('attachment://'.length)
      const response = await props.transport?.request<{ status: number; body: Uint8Array }>({
        kind: 'http', method: 'POST', path: `/attachments/${encodeURIComponent(attachmentId)}/open`,
      })
      if (response && (response.status < 200 || response.status >= 300)) {
        throw new Error(new TextDecoder().decode(Uint8Array.from(response.body)) || `HTTP ${response.status}`)
      }
    } else {
      await props.requestRpc('artifact.open', {
        project_id: projectIdOf(item),
        artifact_id: item.artifact_id,
        path: reference,
      })
    }
  } catch (cause) {
    actionError.value = cause instanceof Error ? cause.message : String(cause)
  }
}

function toggleSelected(id: string): void {
  const next = new Set(selectedSet.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  selectedSet.value = next
}

function clearSelection(): void {
  selectedSet.value = new Set()
}

/* ---- 拖动连续选中 ---- */
// user:“支持鼠标拖动、触屏滑动连续选中多个条目”+(按下后拖过的条目进入选中，反向拖回同一格则取消；
// 只在越过位移阈值后接管，单击打开、双击与右键菜单照旧；鼠标与触屏统一走 pointer 事件。)
interface DragPaintState {
  pointerId: number
  startX: number
  startY: number
  /** 越过阈值进入拖选之前，任何移动都可能只是一次单击。 */
  active: boolean
  /** 上一个经过的条目：同一格里的反复移动不重复切换。 */
  lastId: string
  /** 本次拖动改过的条目 → 它原来的选中状态，反向拖回时据此还原。 */
  painted: Map<string, boolean>
}
/** 位移超过这个像素数才算拖动，免得手抖把单击变成拖选。 */
const DRAG_THRESHOLD = 4
let dragPaint: DragPaintState | null = null
/** 拖选松手后紧跟的那次 click 要吞掉，否则顺带就把文件打开了。 */
let suppressClickOnce = false

function dragItemIdAt(x: number, y: number): string | null {
  const node = document.elementFromPoint(x, y) as HTMLElement | null
  return (node?.closest('[data-material]') as HTMLElement | null)?.dataset.material ?? null
}

function paintDragItem(id: string, state: DragPaintState): void {
  const original = state.painted.get(id)
  const next = new Set(selectedSet.value)
  if (original === undefined) {
    state.painted.set(id, next.has(id))
    if (next.has(id)) next.delete(id)
    else next.add(id)
  } else {
    // 反向拖回已经改过的条目：还原原状，等于取消这一格的拖选。
    state.painted.delete(id)
    if (original) next.add(id)
    else next.delete(id)
  }
  selectedSet.value = next
}

function onDragPointerDown(event: PointerEvent): void {
  if (event.pointerType === 'mouse' && event.button !== 0) return
  const target = event.target as HTMLElement | null
  // 勾选框、⋯ 菜单、星标这类按钮自己管点击，不能当成拖选的起点。
  if (target?.closest('button, a, input, textarea, select')) return
  const id = (target?.closest('[data-material]') as HTMLElement | null)?.dataset.material
  if (!id) return
  dragPaint = { pointerId: event.pointerId, startX: event.clientX, startY: event.clientY, active: false, lastId: id, painted: new Map() }
  suppressClickOnce = false
}

function onDragPointerMove(event: PointerEvent): void {
  const state = dragPaint
  if (!state || state.pointerId !== event.pointerId) return
  if (!state.active) {
    const dx = event.clientX - state.startX
    const dy = event.clientY - state.startY
    if (Math.abs(dx) < DRAG_THRESHOLD && Math.abs(dy) < DRAG_THRESHOLD) return
    // 触屏竖向滑动是要滚页面，只有横向滑动才进入拖选，免得把滚动抢走。
    if (event.pointerType === 'touch' && Math.abs(dy) > Math.abs(dx)) {
      dragPaint = null
      return
    }
    state.active = true
    suppressClickOnce = true
    ;(event.currentTarget as HTMLElement | null)?.setPointerCapture?.(event.pointerId)
    document.body.classList.add('library-drag-selecting')
    paintDragItem(state.lastId, state)
  }
  // 拖动期间别让浏览器顺手把卡片上的文字也选了。
  event.preventDefault()
  const id = dragItemIdAt(event.clientX, event.clientY)
  if (!id || id === state.lastId) return
  state.lastId = id
  paintDragItem(id, state)
}

function onDragPointerUp(event: PointerEvent): void {
  const state = dragPaint
  if (!state || state.pointerId !== event.pointerId) return
  dragPaint = null
  if (!state.active) return
  ;(event.currentTarget as HTMLElement | null)?.releasePointerCapture?.(event.pointerId)
  document.body.classList.remove('library-drag-selecting')
}

onUnmounted(() => { document.body.classList.remove('library-drag-selecting') })


const selectedItems = computed(() => items.value.filter(item => selectedSet.value.has(item.artifact_id)))

/** 对比最多摆四件：再多就看不清楚了。 */
const comparing = ref(false)
const usageItem = ref<ProjectArtifact | null>(null)
const usageCloseButton = ref<HTMLButtonElement | null>(null)
let usageTrigger: HTMLElement | null = null

function openUsage(item: ProjectArtifact, event: MouseEvent): void {
  usageTrigger = event.currentTarget instanceof HTMLElement ? event.currentTarget : null
  usageItem.value = item
  void nextTick(() => usageCloseButton.value?.focus())
}

function closeUsage(): void {
  usageItem.value = null
  usageTrigger?.focus()
  usageTrigger = null
}
const compareItems = computed(() => selectedItems.value.slice(0, 4))

function openCompare(): void {
  comparing.value = true
  for (const item of compareItems.value) enqueueThumb(item)
  pumpThumbs()
}

async function patch(item: ProjectArtifact, method: string, params: Record<string, unknown>): Promise<void> {
  error.value = ''
  try {
    const result = await props.requestRpc(method, { project_id: projectIdOf(item), artifact_id: item.artifact_id, ...params })
    const fresh = normalizeArtifact((result as { artifact?: unknown }).artifact)
    if (fresh) items.value = items.value.map(entry => entry.artifact_id === fresh.artifact_id ? fresh : entry)
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : String(cause)
  }
}

async function setFavorite(item: ProjectArtifact, favorite: boolean): Promise<void> {
  await patch(item, 'artifact.favorite', { favorite })
}

async function favoriteSelected(favorite: boolean): Promise<void> {
  for (const item of selectedItems.value) {
    if (item.favorite === favorite) continue
    await patch(item, 'artifact.favorite', { favorite })
  }
  clearSelection()
}

/** 新建归档文件夹：应用内输入胶囊替代系统输入框。 */
const pendingFolderName = ref<ProjectArtifact | null>(null)
const folderNameDraft = ref('')

async function confirmFolderName(): Promise<void> {
  const item = pendingFolderName.value
  pendingFolderName.value = null
  const cleaned = folderNameDraft.value.trim().replace(/^\/+|\/+$/g, '')
  if (item && cleaned) await moveToFolder(item, cleaned)
}

async function moveToFolder(item: ProjectArtifact, folder: string): Promise<void> {
  await patch(item, 'artifact.folder', { folder })
}

async function confirmRemove(): Promise<void> {
  const victims = pendingRemove.value || []
  pendingRemove.value = null
  if (!victims.length) return
  error.value = ''
  try {
    // 跨项目选中时按项目分组：删除只作用在每条资料自己的项目里。
    const groups = new Map<string, string[]>()
    for (const item of victims) {
      const projectId = projectIdOf(item)
      groups.set(projectId, [...(groups.get(projectId) ?? []), item.artifact_id])
    }
    for (const [projectId, artifactIds] of groups) {
      await props.requestRpc('artifact.delete', { project_id: projectId, artifact_ids: artifactIds })
    }
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : String(cause)
    return
  }
  clearSelection()
  await reload()
}

async function uploadHere(): Promise<void> {
  if (!props.uploadFiles || uploading.value) return
  uploading.value = true
  error.value = ''
  try {
    await props.uploadFiles(openFolder.value)
    await reload()
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : String(cause)
  } finally {
    uploading.value = false
  }
}

/**
 * 打开「发送到设备」：先确认这条资料在本机有绝对路径，再把设备清单浮在原地。
 *
 * user:“对端离线/未配对给可读原因，不要静默失败”+(没有本机路径的资料根本发不了，
 * 这里当场说明，而不是打开一个空清单让用户猜)。
 */
function openSendToDevice(item: ProjectArtifact, event: MouseEvent): void {
  const path = displayPath(item)
  if (!path) {
    actionError.value = t("这条资料没有本机路径，不能直接发送。")
    return
  }
  const size = typeof item.size === 'number' && item.size > 0 ? item.size : 0
  sendTarget.value = { path, name: item.name || '', size }
  // 菜单贴着点击处出现，但不许跑出窗口。
  const width = 300
  const height = 260
  const left = Math.min(Math.max(8, event.clientX), Math.max(8, window.innerWidth - width - 8))
  const top = Math.min(Math.max(8, event.clientY), Math.max(8, window.innerHeight - height - 8))
  sendStyle.value = { left: `${left}px`, top: `${top}px` }
  sendNotice.value = ''
}

/** 发送真的开始了：给一句本地反馈，传输进度在「设备连接」的传输面板里看。 */
function onSent(payload: { name: string }): void {
  sendTarget.value = null
  sendNotice.value = t("已开始发送：{0}", { 0: payload.name })
}

function openMenu(event: MouseEvent, item: ProjectArtifact): void {
  const children: ContextMenuEntry[] = [
    { id: 'folder-root', get label() { return t("不归档") }, disabled: !folderOf(item), action: () => void moveToFolder(item, '') },
    ...folders.value.map(folder => ({
      id: `folder-${folder}`,
      label: `　`.repeat(folder.split('/').length - 1) + folderName(folder),
      disabled: folderOf(item) === folder,
      action: () => void moveToFolder(item, folder),
    })),
    {
      id: 'folder-new',
      get label() { return t("新建文件夹…") },
      action: () => {
        folderNameDraft.value = ''
        pendingFolderName.value = item
      },
    },
  ]
  openContextMenu({
    event,
    items: [
      // 语义分组：文件级操作与整理操作各成一组（组头可折叠、状态有记忆）；
      // 危险操作不入组，始终裸露在菜单尾部，不能被折叠藏起来。
      { id: 'open', get label() { return t("打开") }, group: MATERIALS_FILE_GROUP, action: () => void openDefault(item) },
      // user:“在资料库条目上补：预览（走统一链路）、转换…、用默认应用打开”+
      // (预览进灯箱、转换产出 Markdown 条目；两者都只调用既有能力。)
      { id: 'preview', get label() { return t("预览") }, group: MATERIALS_FILE_GROUP, action: () => void previewItem(item) },
      ...(item.usage?.entry || item.used_in?.length
        ? [{ id: 'usage', label: t("用法"), group: MATERIALS_FILE_GROUP, action: () => openUsage(item, event) }]
        : []),
      {
        id: 'convert',
        get label() { return convertingId.value === item.artifact_id ? t("转换中…") : t("转换成 Markdown") },
        group: MATERIALS_FILE_GROUP,
        disabled: convertingId.value === item.artifact_id,
        action: () => void convertItem(item),
      },
      { id: 'open-system', get label() { return t("使用默认应用打开") }, group: MATERIALS_FILE_GROUP, action: () => void openWithSystem(item) },
      // user:“文件树、资料库、预览器里对文件加「发送到设备」——列出已信任设备（含在线状态与
      // 直连/中继），选中后开始传输”+(资料库这一条入口：路径取同一条 absoluteArtifactPath，
      // 不另算一遍；发送本身交给统一的设备清单组件)。
      {
        id: 'send',
        get label() { return t("发送到设备") },
        group: MATERIALS_FILE_GROUP,
        action: () => openSendToDevice(item, event),
      },
      { id: 'copy', get label() { return t("复制路径") }, group: MATERIALS_FILE_GROUP, action: () => void (props.copyPath ?? copyText)(displayPath(item)) },
      {
        id: 'favorite',
        label: item.favorite ? t("取消收藏") : t("添加到收藏"),
        group: MATERIALS_ORGANIZE_GROUP,
        action: () => void setFavorite(item, !item.favorite),
      },
      { id: 'folder', type: 'submenu', get label() { return t("归到文件夹") }, group: MATERIALS_ORGANIZE_GROUP, children },
      { type: 'separator' as const, id: 'sep-danger' },
      { id: 'remove', get label() { return t("从资料库移除") }, destructive: true, action: () => { pendingRemove.value = [item] } },
    ],
    ownerId: `material:${item.artifact_id}`,
    ariaLabel: t("{0} 的操作", { 0: item.name }),
    panelAttributes: { 'data-materials-menu': item.artifact_id },
  })
}
</script>
