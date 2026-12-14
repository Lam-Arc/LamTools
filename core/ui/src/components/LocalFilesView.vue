<template>
  <div class="library-local-files" data-ui-id="library.local-files" @keydown.esc="onEscape">
    <!-- (用选中页签标明位置，内容区直接呈现搜索工具和必要状态)。 -->
    <!-- (只有实际断线需要重试；搜索范围直接跟着结果走。) -->
    <div v-if="!atHome && status?.state === 'connection_failed'" class="lf-banner" role="status">
      <SundayStatusMark kind="error" :size="18" />
      <div class="lf-banner-copy"><strong>{{ status.message }}</strong></div>
      <button type="button" class="lf-btn lf-btn-quiet" @click="loadStatus(true)">重试</button>
    </div>

    <!-- The host header has exactly three surfaces: navigation, search or selection actions, and file tools. -->
    <Teleport :to="toolsTarget || 'body'" :disabled="!toolsTarget">
      <div ref="tools" class="lf-tools" @keydown.esc.stop.prevent="onEscape">
        <div class="lf-dock">
          <div v-if="selected.length" class="lf-batchbar sunday-action-group" role="group" aria-label="选中文件操作">
            <span class="lf-selection" aria-live="polite">{{ selected.length }} 项</span>
            <button type="button" title="收藏" aria-label="收藏" @click="batchFavorite"><Star /><span>收藏</span></button>
            <button type="button" title="标签" aria-label="标签" @click="openDialog('tagBatch')"><Tag /><span>标签</span></button>
            <button type="button" title="加入集合" aria-label="加入集合" @click="openCollectionPicker"><FolderPlus /><span>加入集合</span></button>
            <button type="button" title="复制" aria-label="复制" @click="copySelection('copy')"><Copy /><span>复制</span></button>
            <button type="button" title="剪切" aria-label="剪切" @click="copySelection('cut')"><Scissors /><span>剪切</span></button>
            <button v-if="selected.length === 1" type="button" title="重命名" aria-label="重命名" @click="openDialog('rename')">
              <PencilLine /><span>重命名</span>
            </button>
            <button type="button" class="lf-trash" title="删除" aria-label="删除" @click="openDialog('trash')"><Trash2 /><span>删除</span></button>
            <button type="button" title="取消选择" aria-label="取消选择" @click="exitSelection"><X /><span>取消</span></button>
          </div>
          <label v-else class="lf-search sunday-action-group">
            <Search :size="19" aria-hidden="true" />
            <input v-model="query" type="search" :placeholder="scopeCurrent && browsePath ? '搜索当前目录' : '搜索本机文件'"
              title="输入即搜，支持 size:&gt;1gb、dm:7days" aria-label="搜索本机文件"
              @input="onQueryInput" @keydown.enter="runSearch(true)">
            <button v-if="query" type="button" class="lf-clear" aria-label="清除搜索" @click="clearQuery"><X :size="17" /></button>
          </label>
        </div>
        <div class="lf-capsule sunday-action-group" role="group" aria-label="文件操作">
          <button type="button" :aria-label="multi ? '退出多选' : '多选'" :title="multi ? '退出多选' : '多选'"
            :aria-pressed="multi" :class="{ active: multi }" :disabled="!multi && !items.length" @click="toggleMulti">
            <ListChecks :size="17" aria-hidden="true" />
            <span>多选</span>
          </button>
          <button type="button" aria-label="筛选" title="筛选" :aria-expanded="panel === 'filter'"
            :class="{ active: panel === 'filter' || filtering }" @click="togglePanel('filter')">
            <SlidersHorizontal :size="17" aria-hidden="true" /><span>筛选</span>
          </button>
        </div>
        <section v-if="panel === 'filter'" class="lf-panel lf-filter-panel" role="group" aria-label="文件筛选">
          <div class="lf-panel-line">
            <h3>文件类型</h3>
            <button type="button" class="lf-reset" :disabled="!filtering" @click="resetFilters">重置</button>
          </div>
          <div class="lf-chips sunday-action-group" role="group" aria-label="文件类型">
            <button
              v-for="item in KINDS"
              :key="item.value"
              type="button"
              class="lf-chip"
              :class="{ active: kind === item.value }" :aria-pressed="kind === item.value"
              @click="setKind(item.value)"
            >{{ item.label }}</button>
          </div>
          <div class="lf-panel-line"><h3>搜索范围</h3>
            <div class="lf-scope sunday-action-group" role="group" aria-label="搜索范围">
              <button
                type="button"
                class="lf-scope-btn"
                :class="{ active: !scopeCurrent }" :aria-pressed="!scopeCurrent"
                @click="setScope(false)"
              >{{ searchSource === 'local' ? '本机位置' : '全电脑' }}</button>
              <button
                type="button"
                class="lf-scope-btn"
                :class="{ active: scopeCurrent }" :aria-pressed="scopeCurrent"
                :disabled="!browsePath"
                :title="browsePath ? `只在 ${browsePath} 内搜索` : '先进入一个文件夹'"
                @click="setScope(true)"
              >当前目录</button>
            </div>
          </div>
          <div class="lf-panel-line"><h3>展示方式</h3>
            <div class="lf-view-switch sunday-action-group" role="group" aria-label="展示方式">
              <button type="button" :class="{ active: view === 'list' }" :aria-pressed="view === 'list'" title="紧凑列表" @click="setView('list')">列表</button>
              <button type="button" :class="{ active: view === 'grid' }" :aria-pressed="view === 'grid'" title="网格" @click="setView('grid')">网格</button>
              <button type="button" :class="{ active: view === 'waterfall' }" :aria-pressed="view === 'waterfall'" title="瀑布流" @click="setView('waterfall')">瀑布</button>
            </div>
          </div>
          <div class="lf-panel-line"><h3>排序</h3>
            <select :value="sort" class="lf-sort" aria-label="排序" @change="setSort(($event.target as HTMLSelectElement).value)">
              <option value="relevance">相关度</option>
              <option value="name">名称</option>
              <option value="date_modified">修改时间</option>
              <option value="date_created">创建时间</option>
              <option value="size">大小</option>
            </select>
          </div>
    <!-- (一次查询同时按路径和资产属性收窄范围)。 -->
    <form class="lf-advanced" data-library-apply-filters @submit.prevent="applyFilters(); closePanel()">
      <label v-if="!allAssetsView" class="lf-field"><span>{{ t('目录或磁盘') }}</span><input v-model="filters.scope" data-library-filter-scope type="text" placeholder="E:\\" /></label>
      <label class="lf-field"><span>{{ t('标签') }}</span><input v-model="filters.tags" data-library-filter-tags type="text" :placeholder="t('逗号分隔')" /></label>
      <div class="lf-field"><span>{{ t('最低评分') }}</span>
        <UiSelect :model-value="String(filters.rating)" :options="ratingOptions" :aria-label="t('最低评分')" :menu-min-width="96"
          data-library-filter-rating @update:model-value="filters.rating = Number($event)" />
      </div>
      <label class="lf-field"><span>{{ t('只看收藏') }}</span><input v-model="filters.favorite" class="sunday-checkbox" type="checkbox" /></label>
      <button type="submit" class="lf-btn">{{ t('应用') }}</button>
      <button type="button" class="lf-btn lf-btn-quiet" @click="clearFilters">{{ t('清除筛选') }}</button>
    </form>
        </section>
      </div>
    </Teleport>

    <div class="lf-shell" :class="{ 'has-preview': previewOpen }">
      <aside class="lf-rail" :class="{ open: railOpen }" aria-label="位置与资产">
        <section class="lf-rail-section">
          <h3>位置</h3>
          <button v-if="projectRoot" type="button" class="lf-rail-item"
            :class="{ active: atProjectRoot }" :aria-current="atProjectRoot ? 'location' : undefined"
            :title="projectRoot" @click="openLocation(projectRoot)">
            <FolderOpen :size="14" class="lf-rail-icon" aria-hidden="true" />
            <span class="lf-rail-label">{{ t('当前项目') }}</span>
          </button>
          <button
            v-for="root in locationRoots"
            :key="root.path"
            type="button"
            class="lf-rail-item"
            :class="{ active: mode === 'browse' && browsePath === root.path }"
            :title="root.path"
            @click="openLocation(root.path)"
          >
            <FluentFileIcon class="lf-rail-icon" :path="root.path" :kind="root.drive_type === 'optical' ? 'optical' : root.kind" :directory="true" :size="17" />
            <span class="lf-rail-label">{{ root.name }}</span>
          </button>
        </section>

        <section class="lf-rail-section">
          <h3>我的资产</h3>
          <button
            type="button"
            class="lf-rail-item"
            :class="{ active: mode === 'assets' && assetFilter === 'all' }"
            @click="openAssetFilter('all')"
          ><span class="lf-rail-icon" aria-hidden="true">◇</span><span class="lf-rail-label">全部资产</span></button>
          <button
            type="button"
            class="lf-rail-item"
            :class="{ active: mode === 'assets' && assetFilter === 'favorite' }"
            @click="openAssetFilter('favorite')"
          ><span class="lf-rail-icon" aria-hidden="true">★</span><span class="lf-rail-label">收藏</span></button>
          <button
            type="button"
            class="lf-rail-item"
            :class="{ active: mode === 'assets' && assetFilter === 'five' }"
            @click="openAssetFilter('five')"
          ><span class="lf-rail-icon" aria-hidden="true">✦</span><span class="lf-rail-label">四星以上</span></button>
        </section>

        <section class="lf-rail-section">
          <h3 class="lf-rail-heading">
            集合
            <button type="button" class="lf-icon-btn" :title="t('新建集合')" :aria-label="t('新建集合')" @click="openDialog('newCollection')"><Plus aria-hidden="true" /></button>
          </h3>
          <button
            v-for="collection in collections"
            :key="collection.collection_id"
            type="button"
            class="lf-rail-item"
            :class="{ active: activeCollection?.collection_id === collection.collection_id }"
            :title="collection.kind === 'smart' ? '智能集合：条件自动匹配' : '普通集合'"
            @click="openCollection(collection)"
          >
            <span class="lf-rail-icon" aria-hidden="true">{{ collection.kind === 'smart' ? '⚡' : '▤' }}</span>
            <span class="lf-rail-label">{{ collection.name }}</span>
            <span class="lf-rail-count">{{ collection.count }}</span>
          </button>
        </section>
      </aside>

      <section class="lf-main">
        <!-- (全部磁盘只从地址栏进入，当前路径可就地编辑)。 -->
        <div class="lf-browse-bar">
          <button type="button" class="lf-icon-btn lf-rail-toggle" :title="t('位置、资产与集合')" :aria-label="t('位置')" :aria-expanded="railOpen" @click="railOpen = !railOpen"><PanelLeft aria-hidden="true" /></button>
          <div class="lf-nav">
            <button type="button" class="lf-icon-btn" title="后退" aria-label="后退" :disabled="!canBack" @click="goBack">
              <svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M12.5 5 7 10l5.5 5" stroke-linecap="round" stroke-linejoin="round" /></svg>
            </button>
            <button type="button" class="lf-icon-btn" title="前进" aria-label="前进" :disabled="!canForward" @click="goForward">
              <svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.7"><path d="m7.5 5 5.5 5-5.5 5" stroke-linecap="round" stroke-linejoin="round" /></svg>
            </button>
            <button type="button" class="lf-icon-btn" title="上一级" aria-label="上一级" :disabled="!browsePath" @click="goUp">
              <svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.7"><path d="m5 12.5 5-5.5 5 5.5" stroke-linecap="round" stroke-linejoin="round" /></svg>
            </button>
          </div>
          <button type="button" class="lf-icon-btn lf-disk-root" :title="t('全部磁盘')" :aria-label="t('全部磁盘')" :aria-current="atHome ? 'location' : undefined" @click="openLocation('')"><Monitor aria-hidden="true" /></button>
          <input
            v-if="pathEditing"
            ref="pathField"
            v-model="pathInput"
            class="lf-path-input"
            type="text"
            :placeholder="t('输入路径后回车')"
            :aria-label="t('直接输入路径')"
            @keydown.enter="submitPath"
            @keydown.esc.stop="closePathEditor"
          >
          <nav v-else-if="crumbs.length" ref="crumbsEl" class="lf-crumbs" :aria-label="t('路径')">
            <template v-for="(crumb, index) in crumbs" :key="crumb.path">
              <span v-if="index" class="lf-crumb-sep" aria-hidden="true">›</span>
              <span v-if="index === crumbs.length - 1" class="lf-crumb current" aria-current="location" :title="crumb.path">{{ crumb.label }}</span>
              <button v-else type="button" class="lf-crumb" :title="crumb.path" @click="openLocation(crumb.path)">{{ crumb.label }}</button>
            </template>
          </nav>
          <span v-else-if="atHome" class="lf-home-crumb">{{ t('此电脑') }}</span>
          <button v-if="!pathEditing" ref="pathTrigger" type="button" class="lf-icon-btn" :title="t('直接输入路径')" :aria-label="t('直接输入路径')" @click="openPathEditor"><MapPin aria-hidden="true" /></button>
          <button v-if="atHome" type="button" class="lf-icon-btn" :title="t('刷新')" :aria-label="t('刷新')" :disabled="loadingDrives" @click="refreshCurrent"><RefreshCw aria-hidden="true" /></button>
        </div>

        <div v-if="!atHome" class="lf-toolbar">
          <span class="lf-result-summary">
            <template v-if="mode === 'browse'">{{ items.length }} 个项目</template>
            <template v-else-if="total !== null">{{ total.toLocaleString() }} 个结果</template>
            <!-- (结果旁显示生效的文件类型，并可直接切回全部类型)。 -->
            <button v-if="mode === 'search' && kindFiltered" type="button" class="lf-chip"
              :title="t('显示全部类型')" :aria-label="t('显示全部类型')" @click="setKind('all')">
              {{ activeKindLabel }} <X :size="12" aria-hidden="true" />
            </button>
          </span>
          <div class="lf-actions">
            <UiSelect v-if="browsePath" class="lf-duplicate-select" :aria-label="t('查找重复文件')" :disabled="loading"
              :model-value="mode === 'duplicates' ? duplicateMethod : ''" :options="duplicateOptions" :menu-min-width="140"
              @update:model-value="selectDuplicates" />
            <button type="button" class="lf-icon-btn" :title="t('新建文件')" :aria-label="t('新建文件')" @click="openDialog('newFile')"><FilePlus2 aria-hidden="true" /></button>
            <button type="button" class="lf-icon-btn" :title="t('新建文件夹')" :aria-label="t('新建文件夹')" @click="openDialog('mkdir')"><FolderPlus aria-hidden="true" /></button>
            <button v-if="clipboard.paths.length && mode === 'browse'" data-library-paste type="button"
              class="lf-icon-btn" :title="t('粘贴') + ' (' + clipboard.paths.length + ')'" :aria-label="t('粘贴')" :disabled="!browsePath || Boolean(pasteProgress)" @click="pasteIntoBrowse"><ClipboardPaste aria-hidden="true" /></button>
            <button v-if="pendingSearchId" type="button" class="lf-btn lf-btn-quiet" @click="stopSearch">停止搜索</button>
            <button v-else-if="!error" type="button" class="lf-icon-btn" :title="t('刷新')" :aria-label="t('刷新')" :disabled="loading" @click="refreshCurrent"><RefreshCw aria-hidden="true" /></button>
            <button type="button" class="lf-icon-btn" :title="t('保存为集合')" :aria-label="t('保存为集合')" :disabled="!query && !kindFiltered && !advancedFiltered" @click="saveSmartCollection"><BookmarkPlus aria-hidden="true" /></button>
          </div>
        </div>

        <div v-if="pasteProgress" class="lf-batchbar" role="status" :aria-label="t('文件操作进度')">
          <span>{{ t('已处理 {0} / {1}', { 0: pasteProgress.done, 1: pasteProgress.total }) }}</span>
          <progress :value="pasteProgress.done" :max="pasteProgress.total" :aria-label="t('文件操作进度')" />
          <button type="button" class="lf-btn lf-btn-quiet" data-library-cancel-paste
            :disabled="pasteProgress.cancelled" @click="pasteProgress.cancelled = true">{{ t('停止剩余项') }}</button>
        </div>

        <div v-if="searchNotice && !error && status?.state !== 'connection_failed'" role="status"
          class="lf-search-notice" :title="indexReason">{{ searchNotice }}</div>
        <div v-if="error && status?.state !== 'connection_failed'" class="lf-error" role="alert">
          <SundayStatusMark kind="error" :size="18" />
          <span>{{ error }}</span>
          <button type="button" class="lf-btn lf-btn-quiet" @click="refreshCurrent">重试</button>
        </div>

        <div v-if="!atHome && view === 'details' && items.length" class="lf-details-header" aria-hidden="true">
          <span>{{ t('名称和路径') }}</span><span>{{ t('大小') }}</span><span>{{ t('修改时间') }}</span><span>{{ t('资产') }}</span>
        </div>
        <div ref="resultsEl" class="lf-results" :class="[atHome ? 'lf-results-list lf-home' : `lf-results-${view}`, { 'lf-results-virtual': virtualRows }]"
          :style="{ '--lf-row-height': listRowHeight + 'px' }" @scroll="onResultsScroll">
          <LocalFilesHome v-if="atHome" :drives="drives" :shortcuts="shortcuts" :busy="loadingDrives"
            :failed="drivesError" :has-recent="!!items.length" :format-size="formatSize"
            @navigate="openLocation" @clear="clearActivity" />
          <div v-if="!atHome && loading && !items.length" class="lf-loading" role="status">
            <SundayStatusMark kind="loading" :size="18" />正在搜索…
          </div>
          <div v-else-if="!atHome && !items.length && !error && !searchStopped && status?.state !== 'connection_failed'" class="lf-empty">
            <SundayStatusMark kind="empty" />
            <p v-if="mode === 'duplicates'">{{ t('没有找到符合条件的重复文件') }}</p>
            <p v-else-if="mode === 'browse'">这个文件夹是空的。</p>
            <p v-else-if="searchNotice && total === null && query">已查位置中没有匹配项。</p>
            <p v-else-if="query">没有找到匹配的文件。</p>
            <p v-else>输入关键词开始搜索，或从左侧进入一个磁盘。</p>
          </div>

          <template v-else>
          <div v-if="windowStart" aria-hidden="true" :style="{ height: windowStart * listRowHeight + 'px' }" />
          <template v-for="(item, index) in visibleItems" :key="item.missing && item.asset ? item.asset.asset_id : item.path">
            <div v-if="item.duplicate_group && item.duplicate_group !== visibleItems[index - 1]?.duplicate_group" class="lf-duplicate-group">
              <span>{{ duplicateGroupLabel(item) }}</span>
              <button type="button" class="lf-btn lf-btn-quiet" @click="selectDuplicateGroup(item.duplicate_group)">{{ t('选择本组') }}</button>
            </div>
            <div
              class="lf-item"
              :class="{
                selected: selected.includes(item.path),
                active: activePath === item.path,
                missing: item.missing,
              }"
              :data-path="item.path"
              :aria-pressed="selected.includes(item.path)"
              role="button"
              tabindex="0"
              @click="onItemClick(item, $event)"
              @dblclick="!multi && activateItem(item)"
              @keydown.enter="multi ? toggleSelect(item) : openPreview(item)"
              @keydown.space.prevent="toggleSelect(item)"
            >
              <span v-if="!item.missing && (multi || selected.includes(item.path))" class="lf-check" aria-hidden="true" />
              <div v-observe-icon="item" class="lf-thumb" :data-kind="item.kind">
                <img
                  v-if="!item.missing && thumbs.get(item.path)"
                  :src="thumbs.get(item.path)"
                  :class="{ 'lf-native-icon': hasNativeFileIcon(item.path) }"
                  alt=""
                  loading="lazy"
                  @error="thumbs.delete(item.path)"
                >
                <FluentFileIcon v-else :path="item.path" :kind="item.kind" :directory="item.is_dir" :size="28" />
              </div>
              <div class="lf-item-main">
                <span class="lf-item-name" :title="item.name">{{ item.asset?.display_name || item.name }}</span>
                <span class="lf-item-dir" :title="item.directory">{{ compactLocation(item.directory) }}</span>
              </div>
              <div v-if="atHome && item.visited" class="lf-item-meta lf-activity">
                <span>{{ t(item.activity || '') }}</span>
                <time class="lf-date" :datetime="item.visited" :title="new Date(item.visited).toLocaleString()">{{ formatActivityTime(item.visited) }}</time>
              </div>
              <div v-else class="lf-item-meta">
                <span class="lf-size">{{ item.is_dir ? '—' : formatSize(item.size) }}</span>
                <span class="lf-date">{{ formatDate(item.modified_at) }}</span>
              </div>
              <div v-if="!atHome" class="lf-item-marks">
                <span v-if="item.asset?.favorite" class="lf-mark favorite" title="已收藏">★</span>
                <span v-if="item.asset?.rating" class="lf-mark rating">{{ item.asset.rating }}</span>
                <span v-for="tag in (item.asset?.tags || []).slice(0, 2)" :key="tag" class="lf-mark tag">{{ tag }}</span>
                <span v-if="item.missing" class="lf-mark offline">离线</span>
              </div>
            </div>
          </template>
          <div v-if="windowEnd < items.length" aria-hidden="true" :style="{ height: (items.length - windowEnd) * listRowHeight + 'px' }" />
          </template>

          <div v-if="loading && items.length" class="lf-loading lf-loading-inline" role="status">
            <SundayStatusMark kind="loading" :size="18" />加载更多…
          </div>
        </div>
      </section>

      <aside v-if="previewOpen" class="lf-preview" aria-label="文件预览">
        <header class="lf-preview-head">
          <img v-if="!preview?.missing && hasNativeFileIcon(activePath) && thumbs.has(activePath)" class="lf-preview-icon lf-native-icon"
            :src="thumbs.get(activePath)" alt="" width="26" height="26" @error="thumbs.delete(activePath)">
          <FluentFileIcon v-else class="lf-preview-icon" :path="activePath" :kind="preview?.kind" :directory="preview?.is_dir" :size="26" />
          <div class="lf-preview-title" :title="preview?.path || activePath">
            <h3>{{ preview?.name || baseName(activePath) }}</h3>
            <span>{{ preview ? `${formatSize(preview.size)} · ${formatDate(preview.modified_at)}` : '' }}</span>
          </div>
          <div class="lf-preview-actions">
            <button v-if="preview?.text_editable && !preview.missing && previewRoute?.kind === 'markdown'" type="button" class="lf-icon-btn" :title="t('在笔记中打开')" :aria-label="t('在笔记中打开')" @click="emit('edit-note', preview.path)"><NotebookPen aria-hidden="true" /></button>
            <button v-else-if="canEditFile && preview?.text_editable && !preview.missing" type="button" class="lf-icon-btn" :title="t('编辑文件')" :aria-label="t('编辑文件')" @click="emit('edit-file', preview.path)"><FilePenLine aria-hidden="true" /></button>
            <button v-if="preview && !preview.missing && previewRoute?.kind === 'native' && previewRoute.family === 'pdf' && previewLightboxAvailable()"
              type="button" class="lf-icon-btn" :title="t('完整预览')" :aria-label="t('完整预览')" @click="openFullPreview"><Maximize2 aria-hidden="true" /></button>
            <button v-else-if="officePdf" type="button" class="lf-icon-btn" :title="t('完整预览')" :aria-label="t('完整预览')"
              @click="openOfficePreview"><Maximize2 aria-hidden="true" /></button>
            <button type="button" class="lf-icon-btn" :title="officeFile ? t('编辑原文件') : t('用系统程序打开')" :aria-label="officeFile ? t('编辑原文件') : t('用系统程序打开')"
              :disabled="previewLoading || preview?.missing" @click="openActive"><component :is="officeFile ? FilePenLine : ExternalLink" :size="16" aria-hidden="true" /></button>
            <button type="button" class="lf-icon-btn" title="在资源管理器中定位" aria-label="在资源管理器中定位" :disabled="previewLoading || preview?.missing" @click="revealActive"><FolderOpen :size="16" aria-hidden="true" /></button>
            <button type="button" class="lf-icon-btn" title="关闭预览" aria-label="关闭预览" @click="closePreview"><X :size="16" aria-hidden="true" /></button>
          </div>
        </header>

        <div class="lf-preview-body">
          <div v-if="previewLoading" class="lf-loading" role="status"><SundayStatusMark kind="loading" :size="18" />读取中…</div>
          <div v-else-if="preview?.error" class="lf-empty"><SundayStatus kind="error" stacked>{{ preview.error }}</SundayStatus></div>
          <template v-else-if="preview">
            <!-- (原图通过桌面允许的跨源请求加载，失败时尝试已支持的缩略图转换)。 -->
            <div v-if="imageFallback === 'recovering'" class="lf-loading" role="status"><SundayStatusMark kind="loading" :size="18" />{{ t('正在读取图片') }}</div>
            <div v-else-if="imageFallback === 'failed'" class="lf-format-card" role="alert">
              <SundayStatusMark kind="error" :size="36" />
              <p>{{ t('无法预览这张图片，请用默认应用打开。') }}</p>
            </div>
            <div v-else-if="previewImage" class="lf-image-stage">
              <img :key="preview.path" crossorigin="anonymous" :src="previewImage" :alt="preview.name" :style="{ transform: `scale(${zoom})` }" @error="recoverImagePreview" @dblclick="fullscreen = true">
              <div class="lf-image-tools">
                <button type="button" class="lf-icon-btn" :title="t('缩小')" :aria-label="t('缩小')" @click="zoom = Math.max(0.25, zoom - 0.25)"><Minus aria-hidden="true" /></button>
                <span>{{ Math.round(zoom * 100) }}%</span>
                <button type="button" class="lf-icon-btn" :title="t('放大')" :aria-label="t('放大')" @click="zoom = Math.min(4, zoom + 0.25)"><Plus aria-hidden="true" /></button>
                <!-- (图片图标恢复适屏，向外箭头进入全屏)。 -->
                <button type="button" class="lf-icon-btn" :title="t('适应屏幕')" :aria-label="t('适屏')" @click="zoom = 1"><Image aria-hidden="true" /></button>
                <button type="button" class="lf-icon-btn" :title="t('全屏')" :aria-label="t('全屏')" @click="fullscreen = true"><Expand aria-hidden="true" /></button>
              </div>
            </div>
            <div v-else-if="previewRoute?.kind === 'native' && ['video', 'audio'].includes(previewRoute.family)" class="lf-media">
              <PreviewMediaPlayer :key="preview.path" cross-origin="anonymous" :src="mediaUrl" :title="preview.name"
                :mime="previewRoute.mime" />
            </div>
            <PreviewPdfViewer v-else-if="previewRoute?.kind === 'native' && previewRoute.family === 'pdf'"
              :key="preview.path" class="lf-pdf-viewer" :title="preview.name" :byte-length="preview.size" :open-ranges="openPdfRanges" />
            <!-- (Office 点开直接预览，编辑原件从预览标题旁进入)。 -->
            <div v-else-if="officeLoading" class="lf-loading" role="status"><SundayStatusMark kind="loading" :size="18" />{{ t('正在生成预览…') }}</div>
            <PreviewPdfViewer v-else-if="officePdf" :key="officePdf.id" class="lf-pdf-viewer" data-library-office-pdf
              :title="preview.name" :byte-length="officePdf.size" :open-ranges="openOfficeRanges" />
            <div v-else-if="previewRoute?.kind === 'local'" class="lf-format-card">
              <FluentFileIcon :path="preview.path" :kind="preview.kind" :size="30" />
              <strong>{{ officeFormatLabel }}</strong>
              <button type="button" class="library-button library-button--primary" data-library-open-office
                :disabled="!transport || preview.size > maxFormattedBytes" @click="openOfficePreview">{{ t('查看排版') }}</button>
              <small v-if="preview.size > maxFormattedBytes">{{ t('大文件请用默认应用打开') }}</small>
            </div>
            <div v-else-if="officeFile" class="lf-format-card">
              <FluentFileIcon :path="preview.path" :size="30" />
              <button class="library-button library-button--primary" type="button" @click="openActive">{{ t('编辑原文件') }}</button>
              <small>{{ officeError || t('需要 LibreOffice 才能预览此格式。') }}</small>
            </div>
            <div v-else-if="preview.rows" class="lf-structured-preview">
              <p v-if="preview.rows_truncated" class="lf-hint">{{ t('仅显示部分行、列和单元格') }}</p>
              <table v-if="preview.rows.length" :aria-label="preview.name">
                <tbody>
                  <tr v-for="(row, index) in preview.rows" :key="index">
                    <th scope="row">{{ index + 1 }}</th><td v-for="(cell, column) in row" :key="column" :title="cell">{{ cell }}</td>
                  </tr>
                </tbody>
              </table>
              <p v-else class="lf-hint">{{ t('表格为空') }}</p>
            </div>
            <div v-else-if="preview.entries" class="lf-structured-preview" data-library-archive>
              <p v-if="preview.entries_truncated" class="lf-hint">{{ t('仅显示前 200 项') }}</p>
              <ul v-if="preview.entries.length" :aria-label="t('压缩包目录')">
                <li v-for="(entry, index) in preview.entries" :key="index">
                  <FluentFileIcon :path="entry.name" :directory="entry.is_dir" :size="14" />
                  <span :title="entry.name">{{ entry.name }}</span><small v-if="!entry.is_dir">{{ formatSize(entry.size) }}</small>
                </li>
              </ul>
              <p v-else class="lf-hint">{{ t('压缩包为空') }}</p>
            </div>
            <div v-else-if="preview.text !== undefined && (preview.text_encoding || preview.text_editable || preview.text)" class="lf-text" data-library-preview-text>
              <p v-if="preview.text_truncated">{{ t('仅显示文件开头') }}</p>
              <p v-if="preview.text_encoding && !preview.text_editable" class="lf-hint">{{ t('{0} · 只读预览', { 0: preview.text_encoding }) }}</p>
              <MarkdownRenderer v-if="previewRoute?.kind === 'markdown'" :content="preview.text" :file-references="false" />
              <pre v-else-if="preview.text">{{ preview.text }}</pre>
              <p v-else class="lf-hint">{{ t('文件为空') }}</p>
            </div>
            <div v-else-if="preview.is_dir" class="lf-folder-info">
              <p>文件夹 · {{ preview.entry_count ?? 0 }} 个项目</p>
              <button type="button" class="lf-btn" @click="openLocation(preview.path)">进入文件夹</button>
            </div>
            <div v-else class="lf-format-card">
              <img v-if="hasNativeFileIcon(activePath) && thumbs.has(activePath)" class="lf-native-icon"
                :src="thumbs.get(activePath)" alt="" width="48" height="48" @error="thumbs.delete(activePath)">
              <FluentFileIcon v-else :path="preview.path" :kind="preview.kind" :size="48" />
              <small>{{ hasNativeFileIcon(activePath) ? t('此类型仅显示文件信息') : previewRoute?.kind === 'unsupported' ? previewRoute.reason : t('无法生成预览') }}</small>
            </div>
          </template>
        </div>

        <footer v-if="preview && ((!preview.is_dir && !preview.missing) || preview.asset?.missing)" class="lf-asset">
          <details :key="preview.path" :open="Boolean(preview.missing)">
          <summary><Tag :size="14" aria-hidden="true" /> {{ t('资产信息') }}</summary>
          <div class="lf-asset-fields">
          <div class="lf-asset-row">
            <button
              type="button"
              class="lf-star"
              :class="{ on: preview.asset?.favorite }"
              :aria-pressed="Boolean(preview.asset?.favorite)"
              :disabled="preview.missing"
              title="收藏"
              @click="toggleFavorite"
            >★</button>
            <div class="lf-stars" role="group" aria-label="评分">
              <button
                v-for="star in 5"
                :key="star"
                type="button"
                class="lf-star"
                :class="{ on: (preview.asset?.rating || 0) >= star }"
                :title="`${star} 星`"
                :disabled="preview.missing"
                @click="setRating(star)"
              >★</button>
            </div>
            <span class="lf-asset-hint">{{ preview.asset ? '已纳入资产' : '收藏或评分后成为资产' }}</span>
          </div>
          <label class="lf-field">
            <span>显示名</span>
            <input
              :value="preview.asset?.display_name || ''"
              :placeholder="preview.name"
              :disabled="preview.missing"
              @change="patchAsset({ display_name: ($event.target as HTMLInputElement).value })"
            >
          </label>
          <div class="lf-tags">
            <span
              v-for="tag in preview.asset?.tags || []"
              :key="tag"
              class="lf-tag"
            >
              {{ tag }}
              <button v-if="!preview.missing" type="button" title="移除标签" @click="removeTag(tag)">×</button>
            </span>
            <input
              v-model="tagDraft"
              class="lf-tag-input"
              placeholder="加标签后回车"
              :disabled="preview.missing"
              @keydown.enter.prevent="addTag"
            >
          </div>
          <label class="lf-field">
            <span>备注</span>
            <textarea
              rows="2"
              :value="preview.asset?.note || ''"
              :disabled="preview.missing"
              @change="patchAsset({ note: ($event.target as HTMLTextAreaElement).value })"
            />
          </label>
          <div v-if="preview.asset?.missing" class="lf-relink">
            <p>文件当前离线或已移动，资产信息仍在。确认原文件后可以重新关联：</p>
            <div class="lf-relink-row">
              <input v-model="relinkPath" type="text" placeholder="原文件的新路径">
              <button type="button" class="lf-btn" :disabled="!relinkPath.trim()" @click="relinkActive">重新关联</button>
            </div>
          </div>
          <div class="lf-asset-footer">
            <button v-if="!preview.missing" type="button" class="lf-btn lf-btn-quiet" @click="copyNoteLink">{{ t('复制笔记链接') }}</button>
            <button v-if="preview.asset" type="button" class="lf-link-danger" @click="forgetActive">从资产管理中移除（不删文件）</button>
          </div>
          </div>
          </details>
        </footer>
      </aside>
    </div>

    <footer v-if="(!atHome && status) || message || clipboard.paths.length" class="lf-statusbar">
      <span v-if="!atHome && !searchNotice && !error && status?.state !== 'connection_failed'" class="lf-engine"
        :data-state="searchSource === 'everything' ? 'ready' : 'local'" :title="indexReason">
        <span class="lf-engine-dot" aria-hidden="true" />
        {{ engineLabel }}
      </span>
      <template v-if="!atHome && status?.state === 'not_running' && status.can_start && searchSource !== 'everything'">
        <span v-if="status.bundled_setup">全盘搜索尚未启用</span>
        <button type="button" class="lf-btn lf-btn-quiet" :disabled="engineBusy" @click="startEngine">
          {{ status.bundled_setup ? t('启用全盘搜索') : t('启动 Everything') }}
        </button>
      </template>
      <span v-if="!atHome && status?.indexed_items && searchSource !== 'local' && !error" class="lf-engine-detail">
        · 索引 {{ Number(status.indexed_items).toLocaleString() }} 项
      </span>
      <span class="lf-status-spacer" />
      <span v-if="message" class="lf-message">{{ message }}</span>
      <span v-if="clipboard.paths.length" class="lf-clipboard">{{ clipboard.op === 'cut' ? '剪切' : '复制' }} {{ clipboard.paths.length }} 项</span>
    </footer>

    <!-- 全屏图片：一次只做一件事，Esc 或点击空白处退出。 -->
    <div v-if="fullscreen && previewOpen" class="lf-fullscreen" role="dialog" aria-modal="true" :aria-label="t('图片全屏')" @click.self="fullscreen = false">
      <p v-if="imageFallback === 'failed'" role="alert">{{ t('无法预览这张图片，请用默认应用打开。') }}</p>
      <PreviewImageViewer v-else-if="imageFallback !== 'recovering' && fullscreenImage && preview" cross-origin="anonymous" :src="fullscreenImage" :name="preview.name" class="lf-fullscreen-image" />
      <p v-else role="status">{{ t('正在读取图片') }}</p>
      <button type="button" class="lf-fullscreen-close" :title="t('关闭全屏')" :aria-label="t('关闭全屏')" @click="fullscreen = false"><X :size="18" aria-hidden="true" /></button>
      <button v-if="siblings.length > 1" type="button" class="lf-fullscreen-nav prev" :aria-label="t('上一张')" @click="stepSibling(-1)">‹</button>
      <button v-if="siblings.length > 1" type="button" class="lf-fullscreen-nav next" :aria-label="t('下一张')" @click="stepSibling(1)">›</button>
    </div>

    <!-- 集合选择：只列名字，不打断当前结果。 -->
    <div v-if="collectionPickerOpen" class="lf-popover" @click.self="collectionPickerOpen = false">
      <div class="lf-popover-card">
        <h3>加入集合</h3>
        <button
          v-for="collection in collections"
          :key="collection.collection_id"
          type="button"
          class="lf-popover-item"
          @click="addSelectionToCollection(collection.collection_id)"
        >{{ collection.name }} <span>{{ collection.count }}</span></button>
        <p v-if="!collections.length" class="lf-rail-empty"><SundayStatus kind="empty">还没有集合，先新建一个。</SundayStatus></p>
        <button type="button" class="lf-btn lf-btn-quiet" @click="openDialog('newCollectionForSelection')">新建集合并加入</button>
        <button type="button" class="lf-btn lf-btn-quiet" @click="collectionPickerOpen = false">取消</button>
      </div>
    </div>

    <!-- 一次只开一个轻量对话框：重命名、新建、删除、批量标签。 -->
    <div v-if="dialog" class="lf-dialog-backdrop" @click.self="closeDialog">
      <div class="lf-dialog" role="dialog" aria-modal="true">
        <h3>{{ dialogTitle }}</h3>
        <p v-if="dialog === 'trash'" class="lf-dialog-copy">删除到回收站，之后可以从 Windows 回收站还原。</p>
        <p v-if="dialog === 'delete'" class="lf-dialog-copy lf-danger">永久删除后无法从回收站恢复，只对选中的文件生效。</p>
        <p v-if="dialog === 'tagBatch'" class="lf-dialog-copy">给 {{ selected.length }} 个文件加标签，用逗号分隔。</p>
        <input
          v-if="dialog !== 'trash' && dialog !== 'delete'"
          v-model="dialogValue"
          class="lf-dialog-input"
          :placeholder="dialogPlaceholder"
          @keydown.enter="confirmDialog"
        >
        <div class="lf-dialog-actions">
          <button type="button" class="lf-btn lf-btn-quiet" @click="closeDialog">取消</button>
          <button
            type="button"
            class="lf-btn"
            :class="{ 'lf-btn-danger': dialog === 'delete' || dialog === 'trash' }"
            @click="confirmDialog"
          >{{ dialog === 'delete' ? '永久删除' : dialog === 'trash' ? '移到回收站' : '确定' }}</button>
        </div>
      </div>
    </div>
  </div>
  <Teleport to="body">
    <div v-if="officeOpen && preview && officeTab" class="lf-office-overlay" @click.self="closeOfficePreview">
      <section class="lf-office-dialog" role="dialog" aria-modal="true" :aria-label="preview.name"
        data-library-office-preview @keydown.esc.stop.prevent="closeOfficePreview" @keydown.tab="trapDialogTab">
        <button ref="officeClose" type="button" class="library-button lf-office-close" @click="closeOfficePreview">{{ t('关闭预览') }}</button>
        <PreviewPdfViewer v-if="officePdf" :key="officePdf.id" class="lf-office-pdf" :title="preview.name"
          :byte-length="officePdf.size" :open-ranges="openOfficeRanges" />
        <CoreSplitPreview v-else :tab="officeTab" :root="previewDirectory" :transport="transport" />
      </section>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import SundayStatus from '@/components/SundayStatus.vue'
import SundayStatusMark from '@/components/SundayStatusMark.vue'
/**
 * 本机文件：全盘搜索 + 目录浏览 + 预览 + 资产编辑。
 *
 * 搜索优先用 Everything，故障时转用有范围提示的内置搜索（后端 libraryfs.*），浏览走文件系统；两条链路共用
 * 同一个文件身份与资产账本。这里不复制文件、不重建索引，也不把搜索结果
 * 预先写进资产库。
 */
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import UiSelect from '@/components/UiSelect.vue'
import LocalFilesHome from '@/components/LocalFilesHome.vue'
import { useLocalFileHome } from '@/composables/useLocalFileHome'
import { compactLocation, isDesktopPath } from '@/helpers/localFileActivity'
import FluentFileIcon from '@/icons/FluentFileIcon.vue'
import {
  ArrowRight, ChevronDown, ListChecks, PencilLine, Search, BookmarkPlus, ClipboardPaste, Columns3, Copy, Expand, ExternalLink, FilePenLine,
  FilePlus2, FolderInput, FolderOpen, FolderPlus,
  Image, LayoutGrid, List, MapPin, Maximize2, Minus, Monitor, NotebookPen,
  PanelLeft, Pencil, Plus, RefreshCw, Scissors, SlidersHorizontal, Star, Table2, Tag,
  Trash2, X,
} from 'lucide-vue-next'
import type { LamToolsTransport } from '@/transport/index.ts'
import { t } from '@/i18n'
import { backendOriginUrl } from '@/plugins/assets'
import { createPreviewRangeReader, createPreviewTransport, type PreviewRangeReader } from '@/preview/transport'
import { copyText } from '@/helpers/clipboard'
import { fileLocationCrumbs, fileLocationKey, parentFileLocation } from '@/helpers/fileLocation'
import PreviewMediaPlayer from '@/preview/PreviewMediaPlayer.vue'
import { openInLightbox, previewLightboxAvailable } from '@/preview/usePreviewLightbox'
import { filePreviewTarget } from '@/preview/target'
import { previewRasterPath } from '@/preview/resolve'
import { fileExtension, isOfficePath, resolvePreviewRoute } from '@/preview/route'
import { trapDialogTab } from '@/composables/trapDialogTab'
import type { SplitTab } from '@/workspace/types'
import MarkdownRenderer from '@/components/MarkdownRenderer.vue'
const PreviewImageViewer = defineAsyncComponent(() => import('@/preview/PreviewImageViewer.vue'))
const PreviewPdfViewer = defineAsyncComponent(() => import('@/preview/PreviewPdfViewer.vue'))
const CoreSplitPreview = defineAsyncComponent(() => import('@/components/CoreSplitPreview.vue'))

type ViewMode = 'list' | 'details' | 'grid' | 'waterfall'
type Mode = 'home' | 'search' | 'browse' | 'assets' | 'collection' | 'duplicates'
type AssetFilter = 'all' | 'favorite' | 'five'
type DialogKind = 'rename' | 'mkdir' | 'newFile' | 'newCollection' | 'newCollectionForSelection' | 'tagBatch' | 'trash' | 'delete'

interface AssetSummary {
  asset_id: string
  display_name: string
  favorite: boolean
  rating: number
  tags: string[]
  note: string
  missing: boolean
  identity_kind?: string
}

interface FileItem {
  path: string
  name: string
  directory: string
  extension: string
  size: number
  modified_at: string
  created_at?: string
  is_dir: boolean
  kind: string
  missing?: boolean
  asset?: AssetSummary | null
  duplicate_group?: string
  activity?: string
  visited?: string
}

interface PreviewAsset {
  asset_id?: string
  display_name?: string
  favorite?: boolean
  rating?: number
  tags?: string[]
  note?: string
  missing?: boolean
  identity_kind?: string
}

interface PreviewPayload {
  path: string
  name: string
  kind: string
  extension: string
  mime: string
  size: number
  modified_at: string
  is_dir: boolean
  text?: string
  text_editable?: boolean
  text_encoding?: string
  text_truncated?: boolean
  rows?: string[][]
  rows_truncated?: boolean
  entries?: { name: string; size: number; is_dir: boolean }[]
  entries_truncated?: boolean
  entry_count?: number
  error?: string
  missing?: boolean
  asset?: PreviewAsset | null
  siblings?: Array<{ path: string; name: string }>
}

interface CollectionEntry {
  collection_id: string
  name: string
  kind: string
  count: number
  query?: Record<string, unknown>
}

const props = defineProps<{
  toolsTarget?: HTMLElement | null
  requestRpc: (method: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>
  transport?: LamToolsTransport
  requestedFile?: string
  projectRoot?: string
  canEditFile?: boolean
}>()
const emit = defineEmits<{ 'edit-note': [path: string]; 'edit-file': [path: string] }>()

const KINDS = [
  { value: 'all', get label() { return '全部' } },
  { value: 'image', get label() { return '图片' } },
  { value: 'video', get label() { return '视频' } },
  { value: 'audio', get label() { return '音频' } },
  { value: 'document', get label() { return '文档' } },
  { value: 'archive', get label() { return '压缩包' } },
  { value: 'folder', get label() { return '文件夹' } },
]

const status = ref<Record<string, any> | null>(null)
const engineBusy = ref(false)
const searchNotice = ref('')
const searchSource = ref('')
const searchIndexError = ref('')
const pendingSearchId = ref('')
const searchStopped = ref(false)
const { drives, roots, activity, shortcuts, loadingDrives, drivesError, loadRoots } = useLocalFileHome(rpc)
const collections = ref<CollectionEntry[]>([])
const items = ref<FileItem[]>([])
const total = ref<number | null>(null)
const pageHasMore = ref(false)
let nextSearchCursor: string | null = null
const loading = ref(false)
const error = ref('')
const message = ref('')
const query = ref('')
const kind = ref('all')
const sort = ref('relevance')
type AllAssetsSort = 'recent' | 'name' | 'date_modified' | 'size'
const allAssetsSort = ref<AllAssetsSort>('recent')
let allAssetsSpec: Record<string, unknown> | null = null
const sortOptions = computed(() => [
  allAssetsView.value ? { value: 'recent', label: t('最近管理') } : { value: 'relevance', label: t('相关度') },
  { value: 'name', label: t('名称') },
  { value: 'date_modified', label: t('修改时间') },
  ...(allAssetsView.value ? [] : [{ value: 'date_created', label: t('创建时间') }]),
  { value: 'size', label: t('大小') },
])
const ratingOptions = computed(() => [
  { value: '0', label: t('不限') },
  ...Array.from({ length: 5 }, (_, index) => ({ value: String(index + 1), label: `${index + 1} ★` })),
])
const duplicateOptions = computed(() => [
  { value: '', label: t('查找重复文件') },
  { value: 'content', label: t('内容相同') },
  { value: 'name', label: t('同名文件') },
  { value: 'size', label: t('大小相同') },
])
const view = ref<ViewMode>('list')
const mode = ref<Mode>('home')
const atHome = computed(() => mode.value === 'home')
const assetFilter = ref<AssetFilter>('all')
const allAssetsView = computed(() => mode.value === 'assets' && assetFilter.value === 'all')
const browsePath = ref('')
const browseParent = ref('')
const pathInput = ref('')
const pathEditing = ref(false)
const pathField = ref<HTMLInputElement | null>(null)
const pathTrigger = ref<HTMLButtonElement | null>(null)
const railOpen = ref(false)
const scopeCurrent = ref(false)
const filters = reactive({ scope: '', tags: '', rating: 0, favorite: false })
const advancedFiltered = computed(() => Boolean(filters.scope.trim() || filters.tags.trim() || filters.rating || filters.favorite))
const duplicateMethod = ref('')
const directoryViews = new Map<string, ViewMode>()
const activeCollection = ref<CollectionEntry | null>(null)

const selected = ref<string[]>([])
const lastSelectedIndex = ref(-1)
const activePath = ref('')
const preview = ref<PreviewPayload | null>(null)
const previewOpen = ref(false)
const previewLoading = ref(false)
const previewRoute = computed(() => preview.value && !preview.value.is_dir ? resolvePreviewRoute(preview.value.path) : null)
const previewDirectory = computed(() => parentFileLocation(preview.value?.path || ''))
const officeFile = computed(() => Boolean(preview.value && !preview.value.is_dir && isOfficePath(preview.value.path)))
const officePdf = ref<{ id: string; size: number } | null>(null)
const officeLoading = ref(false)
const officeError = ref('')
let officeTimer: ReturnType<typeof setTimeout> | undefined
const maxFormattedBytes = 64 * 1024 * 1024
const officeOpen = ref(false)
const officeClose = ref<HTMLButtonElement | null>(null)
let officeTrigger: HTMLElement | null = null
const officeTab = computed<SplitTab | null>(() => preview.value ? {
  id: 'library-office', kind: 'preview', title: preview.value.name, resource: preview.value.path,
} : null)
const officeFormatLabel = computed(() => {
  const route = previewRoute.value
  if (route?.kind !== 'local') return ''
  return { docx: t('Word 文档'), xlsx: t('Excel 工作簿'), pptx: t('PowerPoint 演示文稿') }[route.renderer]
})
const zoom = ref(1)
const fullscreen = ref(false)
const fullImage = ref('')
const imageFallback = ref<'none' | 'recovering' | 'ready' | 'failed'>('none')
// (让播放器直接以 Range 读取原件，拖动进度无需先装入整个文件)。
const mediaUrl = computed(() => preview.value
  ? createPreviewTransport({ origin: backendOriginUrl() }).url(`/library/raw?path=${encodeURIComponent(preview.value.path)}`)
  : '')
const fullscreenImage = computed(() => imageFallback.value === 'none' && previewRoute.value?.kind === 'native' && previewRoute.value.family === 'image' && !previewRoute.value.raster
  ? mediaUrl.value : previewImage.value)
const previewImage = computed(() => {
  const route = previewRoute.value
  if (!preview.value || route?.kind !== 'native' || route.family !== 'image') return fullImage.value
  if (fullImage.value) return fullImage.value
  return route.raster
    ? createPreviewTransport({ origin: backendOriginUrl() }).url(previewRasterPath(preview.value.path, previewDirectory.value))
    : mediaUrl.value
})
let previewRequest = 0

const tagDraft = ref('')
const relinkPath = ref('')
const clipboard = reactive<{ op: 'copy' | 'cut'; paths: string[] }>({ op: 'copy', paths: [] })
const pasteProgress = ref<{ done: number; total: number; cancelled: boolean } | null>(null)
const collectionPickerOpen = ref(false)
const dialog = ref<DialogKind | null>(null)
const dialogValue = ref('')
const smartSave = ref(false)
const thumbs = reactive(new Map<string, string>())
const siblings = ref<Array<{ path: string; name: string }>>([])
const resultsEl = ref<HTMLElement | null>(null)
const scrollPosition = ref(0)
const viewportHeight = ref(600)
const listRowHeight = 42
const virtualRows = computed(() => (view.value === 'list' || view.value === 'details')
  && mode.value !== 'duplicates' && items.value.length > 160)
const windowStart = computed(() => virtualRows.value
  ? Math.max(0, Math.min(items.value.length - 1, Math.floor(scrollPosition.value / listRowHeight)) - 12)
  : 0)
const windowEnd = computed(() => virtualRows.value
  ? Math.min(items.value.length, Math.ceil((scrollPosition.value + viewportHeight.value) / listRowHeight) + 12)
  : items.value.length)
const visibleItems = computed(() => items.value.slice(windowStart.value, windowEnd.value))

let searchTimer: number | undefined
let thumbTimer: number | undefined
let thumbQueue: string[] = []
let thumbPending = new Set<string>()
let searchToken = 0
let disposed = false
const history = ref<string[]>([''])
const historyIndex = ref(0)

const canBack = computed(() => historyIndex.value > 0)
const canForward = computed(() => historyIndex.value < history.value.length - 1)
const hasMore = computed(() => pageHasMore.value)
const kindFiltered = computed(() => kind.value !== 'all')
const activeKindLabel = computed(() => KINDS.find(item => item.value === kind.value)?.label ?? '')
const engineLabel = computed(() => {
  if (searchSource.value === 'everything' || status.value?.state === 'ready') return 'Everything 索引可用'
  return '内置搜索'
})
const indexReason = computed(() => {
  if (searchSource.value === 'everything') return ''
  const reason = searchIndexError.value || status.value?.state
  if (reason === 'timeout') return 'Everything 索引响应超时'
  if (reason === 'missing_cli') return 'Everything 查询工具不可用'
  if (reason === 'not_running') return 'Everything 未运行'
  if (reason === 'not_installed') return '未安装 Everything'
  if (reason === 'incompatible') return 'Everything 版本不兼容'
  return reason && reason !== 'ready' ? '索引加速暂不可用' : ''
})

const crumbs = computed(() => fileLocationCrumbs(browsePath.value))
const crumbsEl = ref<HTMLElement | null>(null)
watch([browsePath, previewOpen, pathEditing], () => {
  const el = crumbsEl.value
  if (el) el.scrollLeft = el.scrollWidth
}, { flush: 'post' })
// (项目根目录与普通位置共用浏览及历史功能)。
const projectKey = computed(() => fileLocationKey(props.projectRoot || ''))
const atProjectRoot = computed(() => mode.value === 'browse' && !!projectKey.value && fileLocationKey(browsePath.value) === projectKey.value)
const locationRoots = computed(() => projectKey.value
  ? roots.value.filter(root => fileLocationKey(root.path) !== projectKey.value)
  : roots.value)

const dialogTitle = computed(() => {
  switch (dialog.value) {
    case 'rename': return '重命名'
    case 'mkdir': return '新建文件夹'
    case 'newFile': return '新建文件'
    case 'newCollection':
    case 'newCollectionForSelection': return '新建集合'
    case 'tagBatch': return '批量加标签'
    case 'trash': return '移到回收站'
    case 'delete': return '永久删除'
    default: return ''
  }
})
const dialogPlaceholder = computed(() => {
  if (dialog.value === 'rename') return baseName(activePath.value) || '新名称'
  if (dialog.value === 'mkdir') return '文件夹名称'
  if (dialog.value === 'newFile') return '文件名（含扩展名）'
  if (dialog.value === 'tagBatch') return '初音未来, 海报'
  return '集合名称'
})

function rpc<T = Record<string, any>>(method: string, params: Record<string, unknown> = {}): Promise<T> {
  return props.requestRpc(method, params) as Promise<T>
}

function baseName(path: string): string {
  return path.replace(/[\\/]+$/, '').split(/[\\/]/).pop() || path
}

function formatSize(size: number): string {
  let value = Math.max(0, Number(size) || 0)
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let index = 0
  while (value >= 1024 && index < units.length - 1) { value /= 1024; index += 1 }
  return index === 0 ? `${value} B` : `${value.toFixed(1)} ${units[index]}`
}

function formatActivityTime(value: string): string {
  const date = new Date(value)
  if (date.toDateString() === new Date().toDateString()) {
    return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false })
  }
  return date.toLocaleDateString()
}

function formatDate(value: string): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const now = Date.now()
  const diff = now - date.getTime()
  if (diff >= 0 && diff < 86_400_000) return '今天'
  if (diff >= 0 && diff < 172_800_000) return '昨天'
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
}

async function loadStatus(refresh = false): Promise<void> {
  const reconnecting = status.value?.state === 'connection_failed'
  try {
    status.value = await rpc('libraryfs.status', { refresh })
    if (reconnecting) {
      void loadRoots()
      void loadCollections()
      if (refresh) refreshCurrent()
    } else if (refresh && status.value?.available && mode.value === 'search') {
      void runSearch(true)
    }
  } catch {
    // (断线时提供一个重试入口，并避免把断线表示为零结果)。
    status.value = { state: 'connection_failed', message: t('暂时无法连接 Sunday 本机服务') }
    total.value = null
  }
}

async function startEngine(): Promise<void> {
  engineBusy.value = true
  try {
    const result = await rpc('libraryfs.start_engine')
    if (result.error || !result.started) throw new Error(String(result.error || t('无法启动 Everything')))
    message.value = t('已请求启动 Everything，可在索引就绪后重试')
    await loadStatus(true)
  } catch (err) {
    message.value = String(err)
  } finally {
    engineBusy.value = false
  }
}

async function loadCollections(): Promise<void> {
  try {
    const data = await rpc('libraryfs.collection.list')
    collections.value = (data.collections || []) as CollectionEntry[]
  } catch {
    collections.value = []
  }
}

// (编辑查询、离开页面、停止搜索都要中断旧扫描，不让旧结果抢回页面。)
function beginNavigation(): number {
  if (searchTimer) window.clearTimeout(searchTimer)
  const id = pendingSearchId.value
  pendingSearchId.value = ''
  if (id) void rpc('libraryfs.search.cancel', { search_id: id }).catch(() => {})
  searchNotice.value = ''
  searchStopped.value = false
  searchSource.value = ''
  searchIndexError.value = ''
  return ++searchToken
}

function stopSearch(): void {
  beginNavigation()
  loading.value = false
  pageHasMore.value = false
  selected.value = []
  lastSelectedIndex.value = -1
  searchStopped.value = true
  searchNotice.value = '已停止搜索'
}

function onQueryInput(): void {
  if (!query.value.trim() && !allAssetsView.value) {
    clearQuery()
    return
  }
  if (atHome.value) items.value = []
  const token = beginNavigation()
  pageHasMore.value = false
  loading.value = true
  if (!allAssetsView.value && mode.value !== 'search') {
    mode.value = 'search'
    activeCollection.value = null
    assetFilter.value = 'all'
  }
  searchTimer = window.setTimeout(() => {
    if (!disposed && token === searchToken) void runSearch(true)
  }, 260)
}

function clearQuery(): void {
  query.value = ''
  scopeCurrent.value = false
  if (allAssetsView.value) {
    void runSearch(true)
    return
  }
  mode.value = browsePath.value && !advancedFiltered.value && !kindFiltered.value ? 'browse' : 'search'
  activeCollection.value = null
  assetFilter.value = 'all'
  if (mode.value === 'browse') void loadBrowse(browsePath.value, false)
  else void runSearch(true)
}

function setScope(current: boolean): void {
  if (current && !browsePath.value) return
  scopeCurrent.value = current
  filters.scope = ''
  mode.value = 'search'
  void runSearch(true)
}

function setKind(value: string): void {
  kind.value = value
  if (allAssetsView.value) {
    void runSearch(true)
    return
  }
  mode.value = 'search'
  activeCollection.value = null
  assetFilter.value = 'all'
  void runSearch(true)
}

function setSort(value: string): void {
  if (allAssetsView.value) {
    allAssetsSort.value = value === 'name' || value === 'date_modified' || value === 'size' ? value : 'recent'
  } else {
    sort.value = value
  }
  void runSearch(true)
}

function setView(next: ViewMode): void {
  view.value = next
  if (mode.value === 'browse' && browsePath.value) directoryViews.set(browsePath.value, next)
}

// In grids, a screenful can start well past the first thumbnail batch. Observe actual visibility,
// not just the first 144 items in the folder, and never resolve a whole archive of icons up front.
const observedIcons = new WeakMap<Element, FileItem>()
const iconObserver = typeof IntersectionObserver !== 'undefined' ? new IntersectionObserver(entries => {
  const visible: FileItem[] = []
  for (const { isIntersecting, target } of entries) {
    const item = observedIcons.get(target)
    if (isIntersecting && item) visible.push(item)
  }
  scheduleThumbs(visible)
}, { rootMargin: '160px' }) : null
function observeIcon(el: HTMLElement, { value }: { value: FileItem }) {
  if (!iconObserver || observedIcons.get(el) === value) return
  iconObserver.unobserve(el)
  observedIcons.set(el, value)
  if (!value.is_dir && !value.missing && (value.kind === 'image' || hasNativeFileIcon(value.path))) {
    iconObserver.observe(el)
  }
}
const vObserveIcon = {
  mounted: observeIcon,
  updated: observeIcon,
  unmounted(el: HTMLElement) { iconObserver?.unobserve(el) },
}
if (!iconObserver) watch(visibleItems, next => scheduleThumbs(next))

function resetResultsScroll(): void {
  scrollPosition.value = 0
  if (resultsEl.value) resultsEl.value.scrollTop = 0
}

function currentSpec(): Record<string, unknown> {
  return {
    query: query.value,
    kinds: kind.value === 'all' ? [] : [kind.value],
    scope: filters.scope.trim() || (scopeCurrent.value ? browsePath.value : ''),
    tags: filters.tags.split(/[,，]/).map(tag => tag.trim()).filter(Boolean),
    rating_min: Math.max(filters.rating, assetFilter.value === 'five' ? 4 : 0),
    favorite_only: filters.favorite || assetFilter.value === 'favorite',
    sort: sort.value,
    descending: sort.value === 'date_modified' || sort.value === 'date_created',
  }
}

function applyFilters(): void {
  if (allAssetsView.value) {
    void runSearch(true)
    return
  }
  mode.value = 'search'
  activeCollection.value = null
  assetFilter.value = 'all'
  if (searchTimer) window.clearTimeout(searchTimer)
  void runSearch(true)
}

function clearFilters(): void {
  Object.assign(filters, { scope: '', tags: '', rating: 0, favorite: false })
  applyFilters()
}

// Free-text search and smart collections consume the same ordered result protocol.
async function collectResultWindow(
  token: number, append: boolean, limit: number,
  load: (params: Record<string, unknown>) => Promise<Record<string, any>>,
  replaceSelection: () => void,
): Promise<'complete' | 'superseded' | 'expired'> {
  let cursor = append ? nextSearchCursor : null
  let offset = append ? items.value.length : 0
  let remaining = limit
  let firstChunk = true
  if (!append) {
    nextSearchCursor = null
    items.value = []
    total.value = null
    pageHasMore.value = false
  }
  while (remaining > 0) {
    const id = globalThis.crypto?.randomUUID?.() || ('files-' + Date.now() + '-' + Math.random().toString(36).slice(2))
    pendingSearchId.value = id
    let data: Record<string, any>
    try {
      data = await load({
        offset, limit: remaining, resumable: true, search_id: id, ...(cursor ? { cursor } : {}),
      })
    } finally {
      if (pendingSearchId.value === id) pendingSearchId.value = ''
    }
    if (disposed || token !== searchToken) return 'superseded'
    if (data.error) {
      // A Core restart or edited collection invalidates its continuation.
      if ((cursor || append) && data.error.code === 'invalid_search_cursor') return 'expired'
      throw new Error(String(data.error.message || data.error))
    }
    searchNotice.value = data.search_notice || ''
    searchSource.value = data.source || ''
    searchIndexError.value = data.index_error || ''
    const next = (data.items || []) as FileItem[]
    items.value = append || !firstChunk ? [...items.value, ...next] : next
    updatePageInfo(data, next.length)
    if (!append && firstChunk) replaceSelection()
    firstChunk = false
    const following = typeof data.cursor === 'string' && data.cursor ? data.cursor : null
    nextSearchCursor = following
    if (!data.scan_pending || !following || following === cursor) break
    cursor = following
    offset += next.length
    remaining -= next.length
  }
  return 'complete'
}

async function runSearch(reset = true, append = false, allowCursorRestart = true): Promise<void> {
  // An explicit type or advanced filter is a search even without text. A blank box alone never is.
  if (!query.value.trim() && mode.value !== 'assets' && !kindFiltered.value && !advancedFiltered.value) {
    if (!append) await loadBrowse(browsePath.value, false)
    return
  }
  if (mode.value !== 'assets' && mode.value !== 'search') mode.value = 'search'
  if (!status.value) void loadStatus()
  const token = beginNavigation()
  loading.value = true
  error.value = ''
  try {
    const spec = currentSpec()
    const onlyAssets = mode.value === 'assets'
    const allAssets = allAssetsView.value
    if (allAssets && (!append || !allAssetsSpec)) {
      if (searchTimer) window.clearTimeout(searchTimer)
      const { scope: _scope, ...filters } = spec
      // Keep the applied query fixed for all of its pages, not the state of a still-open filter form.
      allAssetsSpec = { ...filters, sort: allAssetsSort.value, descending: allAssetsSort.value === 'date_modified' }
    }
    const appliedAssetsSpec = allAssetsSpec
    const result = await collectResultWindow(token, append, 60,
      async params => {
        if (!allAssets) return rpc('libraryfs.search', { ...spec, ...params, only_assets: onlyAssets })
        const data = await rpc('libraryfs.asset.list', {
          ...appliedAssetsSpec, ...params, ordered_asset_page: true, refresh: true,
        })
        return { ...data, items: (data.assets || []).map(assetAsItem) }
      },
      () => {
        selected.value = []
        lastSelectedIndex.value = -1
        resetResultsScroll()
      },
    )
    if (disposed || token !== searchToken) return
    if (result === 'expired') {
      if (allowCursorRestart) {
        await runSearch(true, false, false)
        return
      }
      nextSearchCursor = null
      throw new Error('继续搜索失败，请刷新后重试。')
    }
    if (status.value?.state === 'connection_failed') void loadStatus()
    if (!append && previewOpen.value && !items.value.some(item => item.path === activePath.value)) closePreview()
  } catch (err) {
    if (token !== searchToken) return
    error.value = `搜索失败：${String(err)}`
    if (!append && !nextSearchCursor) {
      items.value = []
      total.value = null
      pageHasMore.value = false
    }
  } finally {
    if (token === searchToken) loading.value = false
  }
}

function recordLocation(path: string): void {
  const trimmed = history.value.slice(0, historyIndex.value + 1)
  if (trimmed.at(-1) !== path) trimmed.push(path)
  history.value = trimmed
  historyIndex.value = trimmed.length - 1
}

function clearActivity(): void {
  activity.clear()
  items.value = []
  exitSelection()
}

function showHome(pushHistory: boolean): number {
  const token = beginNavigation()
  if (previewOpen.value || selected.value.length || multi.value) exitSelection()
  mode.value = 'home'
  browsePath.value = browseParent.value = pathInput.value = query.value = ''
  activeCollection.value = null
  assetFilter.value = 'all'
  scopeCurrent.value = false
  kind.value = 'all'
  Object.assign(filters, { scope: '', tags: '', rating: 0, favorite: false })
  error.value = ''
  loading.value = false
  pageHasMore.value = false
  total.value = null
  nextSearchCursor = null
  items.value = activity.list()
  resetResultsScroll()
  if (pushHistory) recordLocation('')
  void loadRoots()
  return token
}

async function loadBrowse(path: string, pushHistory = true, append = false): Promise<number> {
  if (!path) return showHome(pushHistory)
  const token = beginNavigation()
  if (!append) {
    query.value = ''
    scopeCurrent.value = false
    kind.value = 'all'
    Object.assign(filters, { scope: '', tags: '', rating: 0, favorite: false })
    if (previewOpen.value || selected.value.length || multi.value) exitSelection()
    items.value = []
    pageHasMore.value = false
    total.value = null
  }
  loading.value = true
  error.value = ''
  mode.value = 'browse'
  activeCollection.value = null
  try {
    const data = await rpc('libraryfs.browse', { path, sort: sort.value, limit: 200, offset: append ? items.value.length : 0 })
    if (disposed || token !== searchToken) return token
    if (data.error) {
      error.value = String(data.error)
      items.value = []
      pageHasMore.value = false
      return token
    }
    browsePath.value = String(data.path || path || '')
    if (!append) view.value = directoryViews.get(browsePath.value) ?? view.value
    browseParent.value = String(data.parent || '')
    pathInput.value = browsePath.value
    // (返回「本机」时显示真实的磁盘入口，前进和后退保留同一条目录历史)。
    const entries: FileItem[] = data.entries || []
    items.value = append ? [...items.value, ...entries] : entries
    updatePageInfo({ total: data.total ?? items.value.length, has_more: data.truncated }, entries.length)
    if (!append) {
      selected.value = []
      resetResultsScroll()
    }
    if (pushHistory) recordLocation(browsePath.value)
  } catch (err) {
    if (token === searchToken) error.value = `无法打开文件夹：${String(err)}`
  } finally {
    if (token === searchToken) loading.value = false
  }
  return token
}

function openLocation(path: string): void {
  railOpen.value = false
  pathEditing.value = false
  query.value = ''
  scopeCurrent.value = false
  void loadBrowse(path)
}

async function openPathEditor(): Promise<void> {
  pathInput.value = browsePath.value
  pathEditing.value = true
  await nextTick()
  pathField.value?.select()
  pathField.value?.focus()
}

async function closePathEditor(): Promise<void> {
  pathEditing.value = false
  await nextTick()
  pathTrigger.value?.focus()
}

function submitPath(): void {
  const value = pathInput.value.trim()
  if (value) openLocation(value)
  void closePathEditor()
}

function goBack(): void {
  if (!canBack.value) return
  historyIndex.value -= 1
  void loadBrowse(history.value[historyIndex.value] || '', false)
}

function goForward(): void {
  if (!canForward.value) return
  historyIndex.value += 1
  void loadBrowse(history.value[historyIndex.value] || '', false)
}

function goUp(): void {
  if (!browsePath.value) return
  openLocation(browseParent.value)
}

function refreshCurrent(): void {
  missingNativeIcons.clear()
  thumbs.clear()
  if (atHome.value) showHome(false)
  else if (mode.value === 'browse') void loadBrowse(browsePath.value, false)
  else if (mode.value === 'duplicates') void selectDuplicates(duplicateMethod.value)
  else if (mode.value === 'collection' && activeCollection.value) void openCollection(activeCollection.value)
  else if (mode.value === 'assets') void loadAssetFilter(assetFilter.value)
  else void runSearch(true)
}

// (重复文件检查接入同一结果区，支持预览和按组批量选择)。
async function selectDuplicates(method: string): Promise<void> {
  if (!method) { await loadBrowse(browsePath.value, false); return }
  const token = beginNavigation()
  duplicateMethod.value = method
  mode.value = 'duplicates'
  view.value = 'list'
  loading.value = true
  error.value = ''
  selected.value = []
  items.value = []
  pageHasMore.value = false
  try {
    const data = await rpc('libraryfs.duplicates', { path: browsePath.value, method })
    if (disposed || token !== searchToken) return
    if (data.error) throw new Error(String(data.error))
    items.value = (data.items || []) as FileItem[]
    total.value = items.value.length
    if (Number(data.total_groups) > Number(data.groups)) {
      message.value = t('共 {0} 组，显示前 {1} 组', { 0: data.total_groups, 1: data.groups })
    }
    resetResultsScroll()
  } catch (err) {
    if (token === searchToken) error.value = String(err)
  } finally {
    if (token === searchToken) loading.value = false
  }
}

function duplicateGroupLabel(item: FileItem): string {
  if (duplicateMethod.value === 'name') return item.name
  return `${duplicateMethod.value === 'content' ? t('内容相同') : t('大小相同')} · ${formatSize(item.size)}`
}

function selectDuplicateGroup(group: string): void {
  selected.value = items.value.filter(item => item.duplicate_group === group && !item.missing).map(item => item.path)
}

function openAssetFilter(filter: AssetFilter): void {
  assetFilter.value = filter
  mode.value = 'assets'
  activeCollection.value = null
  query.value = ''
  browsePath.value = ''
  void loadAssetFilter(filter)
}

async function loadAssetFilter(filter: AssetFilter, append = false): Promise<void> {
  // The full Assets view uses its applied query for both the first page and continuation.
  if (filter === 'all') return runSearch(true, append)
  const token = beginNavigation()
  loading.value = true
  error.value = ''
  try {
    const data = await rpc('libraryfs.asset.list', {
      favorite_only: filter === 'favorite',
      rating_min: filter === 'five' ? 4 : 0,
      sort: 'recent',
      limit: 200,
      offset: append ? items.value.length : 0,
      refresh: true,
    })
    if (disposed || token !== searchToken) return
    const next = (data.assets || []).map(assetAsItem) as FileItem[]
    items.value = append ? [...items.value, ...next] : next
    updatePageInfo(data, next.length)
    if (!append) { selected.value = []; resetResultsScroll() }
  } catch (err) {
    if (token === searchToken) error.value = `读取资产失败：${String(err)}`
  } finally {
    if (token === searchToken) loading.value = false
  }
}

function assetAsItem(record: Record<string, any>): FileItem {
  const path = String(record.path || '')
  return {
    path,
    name: String(record.name || baseName(path)),
    directory: parentFileLocation(path),
    extension: String(record.extension || ''),
    size: Number(record.size || 0),
    modified_at: record.mtime_ns ? new Date(Number(record.mtime_ns) / 1e6).toISOString() : '',
    is_dir: Boolean(record.is_dir),
    kind: String(record.kind || kindFromExtension(record.extension, Boolean(record.is_dir))),
    missing: Boolean(record.missing),
    asset: (record.asset as AssetSummary | undefined) ?? {
      asset_id: record.asset_id,
      display_name: record.display_name || '',
      favorite: Boolean(record.favorite),
      rating: Number(record.rating || 0),
      tags: Array.isArray(record.tags) ? record.tags : [],
      note: record.note || '',
      missing: Boolean(record.missing),
      identity_kind: record.identity_kind,
    },
  }
}

function kindFromExtension(extension: unknown, isDir: boolean): string {
  if (isDir) return 'folder'
  const value = String(extension || '').toLowerCase()
  if (['jpg', 'jpeg', 'png', 'gif', 'webp', 'bmp', 'avif', 'svg', 'tif', 'tiff', 'ico'].includes(value)) return 'image'
  if (['mp4', 'mkv', 'avi', 'mov', 'wmv', 'webm'].includes(value)) return 'video'
  if (['mp3', 'wav', 'flac', 'm4a', 'ogg'].includes(value)) return 'audio'
  return 'document'
}

async function openCollection(collection: CollectionEntry, append = false, allowCursorRestart = true): Promise<void> {
  const token = beginNavigation()
  activeCollection.value = collection
  mode.value = 'collection'
  loading.value = true
  error.value = ''
  try {
    const result = await collectResultWindow(token, append, 300,
      params => rpc('libraryfs.collection.items', { ...params, collection_id: collection.collection_id }),
      () => { selected.value = []; resetResultsScroll() },
    )
    if (disposed || token !== searchToken) return
    if (result === 'expired') {
      if (allowCursorRestart) await openCollection(collection, false, false)
      else {
        nextSearchCursor = null
        throw new Error('继续搜索失败，请刷新后重试。')
      }
    }
  } catch (err) {
    if (token === searchToken) {
      error.value = `读取集合失败：${String(err)}`
      if (!nextSearchCursor) {
        if (!append) items.value = []
        pageHasMore.value = false
      }
    }
  } finally {
    if (token === searchToken) loading.value = false
  }
}

function updatePageInfo(data: Record<string, any>, loaded: number): void {
  total.value = data.total == null ? null : Number(data.total)
  pageHasMore.value = data.has_more ?? (loaded > 0 && (total.value === null || items.value.length < total.value))
}

async function onItemClick(item: FileItem, event: MouseEvent): Promise<void> {
  // (离线记录只供查看和重新关联，不能把旧路径当成原文件操作)。
  if (item.missing) {
    selected.value = []
    await openPreview(item)
    return
  }
  if (multi.value || event.ctrlKey || event.metaKey) {
    if (previewOpen.value) closePreview()
    toggleSelect(item)
    return
  }
  if (event.shiftKey && lastSelectedIndex.value >= 0) {
    const index = items.value.findIndex(entry => entry.path === item.path)
    if (index >= 0) {
      const [start, end] = [lastSelectedIndex.value, index].sort((a, b) => a - b)
      selected.value = items.value.slice(start, end + 1).filter(entry => !entry.missing).map(entry => entry.path)
    }
    return
  }
  selected.value = [item.path]
  lastSelectedIndex.value = items.value.findIndex(entry => entry.path === item.path)
  await openPreview(item)
}

function toggleSelect(item: FileItem): void {
  if (item.missing) return
  const { path } = item
  const index = selected.value.indexOf(path)
  if (index >= 0) selected.value.splice(index, 1)
  else selected.value.push(path)
  lastSelectedIndex.value = items.value.findIndex(entry => entry.path === path)
}

async function activateItem(item: FileItem): Promise<void> {
  if (item.missing) {
    await openPreview(item)
    return
  }
  if (item.is_dir) {
    openLocation(item.path)
    return
  }
  if (isOfficePath(item.path)) {
    if (!previewOpen.value || activePath.value !== item.path) await openPreview(item)
    return
  }
  await openPreview(item)
  if (activePath.value === item.path && !preview.value?.error) await openActive()
}

function showMissingAsset(item: FileItem): void {
  item.missing = true
  selected.value = selected.value.filter(path => path !== item.path)
  preview.value = {
    path: item.path, name: item.name, kind: item.kind, extension: item.extension,
    mime: '', size: item.size, modified_at: item.modified_at, is_dir: item.is_dir,
    missing: true, error: '资产对应的文件暂不可用。',
    asset: item.asset ? { ...item.asset, missing: true } : null,
  }
}

// (历史中的原件可能已被移动；宿主只回错误时也保留文件名并停用失效操作)。
function showUnavailablePreview(item: FileItem, reason: string): void {
  selected.value = selected.value.filter(path => path !== item.path)
  siblings.value = []
  preview.value = {
    path: item.path, name: item.name, kind: item.kind, extension: item.extension,
    mime: '', size: item.size, modified_at: item.modified_at, is_dir: item.is_dir,
    missing: true, error: reason || t('文件暂不可用'),
  }
}

async function openPreview(item: FileItem): Promise<void> {
  const request = ++previewRequest
  activePath.value = item.path
  previewOpen.value = true
  previewLoading.value = true
  preview.value = null
  clearTimeout(officeTimer)
  officePdf.value = null
  officeLoading.value = false
  officeError.value = ''
  zoom.value = 1
  fullImage.value = ''
  imageFallback.value = 'none'
  tagDraft.value = ''
  relinkPath.value = ''
  try {
    if (item.missing) {
      showMissingAsset(item)
      return
    }
    // (同一张格式表决定打开方式，复杂文件只由选中的查看器读取)。
    const route = resolvePreviewRoute(item.path)
    const ext = fileExtension(item.path)
    const view = item.is_dir ? 'metadata'
      : ['zip', 'tar', 'jar', 'cbz'].includes(ext) ? 'archive'
      : ['csv', 'tsv'].includes(ext) ? 'table'
      : route.kind === 'text' || route.kind === 'markdown' ? 'text'
      : 'metadata'
    const data = await rpc<PreviewPayload>('libraryfs.preview', { path: item.path, view })
    if (disposed || request !== previewRequest || activePath.value !== item.path) return
    if (item.asset?.asset_id && data?.asset?.asset_id !== item.asset.asset_id) {
      showMissingAsset(item)
      return
    }
    if (!data?.path || data.kind === 'missing') {
      showUnavailablePreview(item, String(data?.error || ''))
      return
    }
    preview.value = data
    if (!data.error && !data.missing && !item.is_dir && data.path && fileLocationKey(data.path) === fileLocationKey(item.path)) {
      activity.add(data, 'preview')
      if (hasNativeFileIcon(item.path)) scheduleThumbs([item])
    }
    siblings.value = data.siblings || []
    if (props.transport && !data.error && !data.is_dir && isOfficePath(item.path)) {
      officeLoading.value = true
      officeTimer = setTimeout(() => { void loadOfficePreview(item.path, request) }, 220)
    }
    if (data.kind === 'image' && (route.kind !== 'native' || data.size > 16 * 1024 * 1024)) {
      await loadFullImage(item.path, request)
    }
  } catch (err) {
    if (request === previewRequest && !disposed) showUnavailablePreview(item, String(err))
  } finally {
    if (request === previewRequest) previewLoading.value = false
  }
}

async function loadFullImage(path: string, request: number): Promise<void> {
  try {
    const data = await rpc('libraryfs.thumbs', { paths: [path], size: 1600 })
    const first = (data.items || [])[0] as Record<string, any> | undefined
    if (!first?.data || disposed || request !== previewRequest) return
    fullImage.value = `data:${first.mime || 'image/jpeg'};base64,${first.data}`
  } catch {
    if (request === previewRequest) fullImage.value = ''
  }
}

async function recoverImagePreview(event: Event): Promise<void> {
  const file = preview.value
  if (!file || (event.currentTarget as HTMLImageElement).getAttribute('src') !== previewImage.value || imageFallback.value === 'recovering') return
  if (fullImage.value) {
    imageFallback.value = 'failed'
    return
  }
  const request = previewRequest
  imageFallback.value = 'recovering'
  await loadFullImage(file.path, request)
  if (disposed || request !== previewRequest) return
  imageFallback.value = fullImage.value ? 'ready' : 'failed'
}

function closePreview(): void {
  closeOfficePreview()
  ++previewRequest
  clearTimeout(officeTimer)
  officePdf.value = null
  officeLoading.value = false
  previewOpen.value = false
  activePath.value = ''
  preview.value = null
  fullscreen.value = false
}

function stepSibling(direction: number): void {
  if (!preview.value || siblings.value.length < 2) return
  const current = siblings.value.findIndex(item => item.path === preview.value?.path)
  const next = siblings.value[(current + direction + siblings.value.length) % siblings.value.length]
  if (!next) return
  const item = items.value.find(entry => entry.path === next.path) || assetAsItem({ path: next.path, name: next.name })
  void openPreview(item)
  fullscreen.value = true
}

const nativeIconExtensions = new Set(['exe', 'dll', 'pyd', 'ocx', 'cpl', 'scr', 'ico', 'icl', 'cur', 'lnk', 'url'])
const missingNativeIcons = new Set<string>()

function hasNativeFileIcon(path: string): boolean {
  return nativeIconExtensions.has(fileExtension(path))
}

// (仅请求本机文件的图标，近期记录不自动读取图片内容或解析快捷方式)。
function scheduleThumbs(list: FileItem[]): void {
  for (const item of list) {
    const native = hasNativeFileIcon(item.path)
    if (!isDesktopPath(item.path) || item.missing || item.is_dir
      || (atHome.value ? !native || /\.(lnk|url)$/i.test(item.path) : item.kind !== 'image' && !native)
      || thumbs.has(item.path) || thumbPending.has(item.path) || missingNativeIcons.has(item.path)) continue
    if (thumbPending.size >= 144) break
    thumbPending.add(item.path)
    thumbQueue.push(item.path)
  }
  if (thumbQueue.length && !thumbTimer) thumbTimer = window.setTimeout(() => void flushThumbs(), 60)
}

async function flushThumbs(): Promise<void> {
  const batch = thumbQueue.splice(0, 36)
  const requested = new Map(batch.map(path => [fileLocationKey(path), path]))
  try {
    if (!batch.length || disposed) return
    const data = await rpc('libraryfs.thumbs', { paths: batch, size: 320 })
    if (disposed) return
    for (const entry of (data.items || []) as Array<Record<string, any>>) {
      const path = requested.get(fileLocationKey(String(entry.path)))
      if (!path) continue
      if (entry.data && (!hasNativeFileIcon(path) || entry.mime === 'image/png')) {
        if (thumbs.size >= 240) {
          const oldest = thumbs.keys().next().value
          if (oldest) thumbs.delete(oldest)
        }
        thumbs.set(path, `data:${entry.mime || 'image/jpeg'};base64,${entry.data}`)
      } else if (hasNativeFileIcon(path)) {
        if (missingNativeIcons.size >= 240) {
          const oldest = missingNativeIcons.values().next().value
          if (oldest) missingNativeIcons.delete(oldest)
        }
        missingNativeIcons.add(path)
      }
    }
  } catch {
    // A missing thumbnail keeps its existing file-type cover.
  } finally {
    for (const path of batch) thumbPending.delete(path)
    thumbTimer = !disposed && thumbQueue.length ? window.setTimeout(() => void flushThumbs(), 40) : undefined
  }
}

function onResultsScroll(): void {
  const element = resultsEl.value
  if (!element) return
  scrollPosition.value = element.scrollTop
  viewportHeight.value = element.clientHeight || 600
  if (loading.value || !hasMore.value) return
  if (element.scrollTop + element.clientHeight >= element.scrollHeight - 240) {
    // (各视图续读当前查询，集合和资产不会跳回全盘搜索)。
    if (mode.value === 'browse') void loadBrowse(browsePath.value, false, true)
    else if (mode.value === 'collection' && activeCollection.value) void openCollection(activeCollection.value, true)
    else if (mode.value === 'assets') void loadAssetFilter(assetFilter.value, true)
    else void runSearch(false, true)
  }
}

type Panel = 'filter'
const tools = ref<HTMLElement | null>(null)
const panel = ref<Panel | null>(null)
const multi = ref(false)
const filtering = computed(() => advancedFiltered.value || kindFiltered.value || sort.value !== 'relevance' || scopeCurrent.value)
function closePanel(restoreFocus = false): void {
  if (restoreFocus && panel.value) tools.value?.querySelector<HTMLButtonElement>('[aria-expanded="true"]')?.focus()
  panel.value = null
}
function togglePanel(next: Panel): void {
  railOpen.value = false
  panel.value = panel.value === next ? null : next
}
function dismissOutside(event: Event): void {
  const target = event.target as Element
  if (target.closest?.('[data-full-area-back]')) return
  const owner = tools
  if (panel.value && !owner.value?.contains(target)) closePanel()
  if (railOpen.value && !(event.target as Element)?.closest?.('.lf-rail, .lf-rail-toggle')) railOpen.value = false
}
function resetFilters(): void {
  sort.value = 'relevance'
  scopeCurrent.value = false
  kind.value = 'all'
  clearFilters()
}
function exitSelection(): void {
  multi.value = false
  selected.value = []
  lastSelectedIndex.value = -1
  closePreview()
}
function toggleMulti(): void {
  closePanel()
  if (multi.value) exitSelection()
  else {
    if (previewOpen.value) closePreview()
    multi.value = true
  }
}

// Close the topmost local layer first. Never forward the same Back twice.
function handleBack(): boolean {
  if (officeOpen.value) closeOfficePreview()
  else if (fullscreen.value) fullscreen.value = false
  else if (dialog.value) closeDialog()
  else if (collectionPickerOpen.value) collectionPickerOpen.value = false
  else if (panel.value) closePanel(true)
  else if (railOpen.value) railOpen.value = false
  else if (previewOpen.value || selected.value.length || multi.value) exitSelection()
  else if (mode.value === 'assets' || mode.value === 'collection') openLocation('')
  else if (query.value) clearQuery()
  else if (kindFiltered.value) { kind.value = 'all'; clearQuery() }
  else if (advancedFiltered.value) clearFilters()
  else if (browsePath.value && canBack.value) goBack()
  else if (browsePath.value) goUp()
  else return false
  return true
}
defineExpose({ handleBack })

function onEscape(): void { handleBack() }

async function updateAssetOnItem(path: string, patch: Record<string, unknown>): Promise<void> {
  const data = await rpc('libraryfs.asset.update', { path, ...patch })
  const asset = data.asset as Record<string, any> | undefined
  if (!asset) return
  const summary: AssetSummary = {
    asset_id: String(asset.asset_id || ''),
    display_name: String(asset.display_name || ''),
    favorite: Boolean(asset.favorite),
    rating: Number(asset.rating || 0),
    tags: Array.isArray(asset.tags) ? asset.tags as string[] : [],
    note: String(asset.note || ''),
    missing: Boolean(asset.missing),
    identity_kind: String(asset.identity_kind || ''),
  }
  const item = items.value.find(entry => entry.path === path)
  if (item) {
    item.asset = summary
    if (!summary.missing && !data.error) activity.add(item, 'asset')
  }
  if (preview.value && preview.value.path === path) {
    preview.value.asset = { ...(preview.value.asset || {}), ...summary }
  }
}

async function patchAsset(patch: Record<string, unknown>): Promise<void> {
  if (!preview.value || preview.value.missing) return
  try {
    await updateAssetOnItem(preview.value.path, patch)
    message.value = '资产信息已保存'
  } catch (err) {
    message.value = `保存失败：${String(err)}`
  }
}

async function toggleFavorite(): Promise<void> {
  if (!preview.value) return
  await patchAsset({ favorite: !preview.value.asset?.favorite })
}

async function setRating(star: number): Promise<void> {
  if (!preview.value) return
  const current = Number(preview.value.asset?.rating || 0)
  await patchAsset({ rating: current === star ? 0 : star })
}

async function addTag(): Promise<void> {
  const value = tagDraft.value.trim()
  if (!value || !preview.value) return
  tagDraft.value = ''
  await patchAsset({ add_tags: [value] })
}

async function removeTag(tag: string): Promise<void> {
  await patchAsset({ remove_tags: [tag] })
}

async function relinkActive(): Promise<void> {
  if (!preview.value?.asset?.asset_id || !relinkPath.value.trim()) return
  try {
    const data = await rpc('libraryfs.asset.relink', {
      asset_id: preview.value.asset.asset_id,
      path: relinkPath.value.trim(),
    })
    if (data.asset) {
      closePreview()
      refreshCurrent()
    }
    relinkPath.value = ''
    message.value = '已重新关联'
  } catch (err) {
    message.value = `重新关联失败：${String(err)}`
  }
}

async function forgetActive(): Promise<void> {
  if (!preview.value?.asset?.asset_id) return
  try {
    await rpc('libraryfs.asset.forget', { asset_ids: [preview.value.asset.asset_id] })
    const item = items.value.find(entry => entry.path === preview.value?.path)
    if (item) item.asset = null
    preview.value.asset = null
    message.value = '已移除资产记录，磁盘文件未改动'
    await loadCollections()
  } catch (err) {
    message.value = `移除失败：${String(err)}`
  }
}

async function copyNoteLink(): Promise<void> {
  const data = preview.value
  if (!data || data.missing) return
  try {
    const { asset_id: id } = await rpc('libraryfs.asset.link', { path: data.path })
    if (!id) throw new Error(t('找不到文件'))
    const name = data.name.replace(/[\[\]|]/g, ' ').trim()
    await copyText(`[[asset:${id}|${name}]]`)
    message.value = t('链接已复制，可粘贴到笔记')
  } catch (err) {
    message.value = String(err)
  }
}
async function batchFavorite(): Promise<void> {
  if (!selected.value.length) return
  try {
    for (const path of selected.value.slice(0, 200)) {
      await updateAssetOnItem(path, { favorite: true })
    }
    message.value = `已收藏 ${selected.value.length} 项`
    await loadCollections()
  } catch (err) {
    message.value = `批量收藏失败：${String(err)}`
  }
}

async function batchTag(): Promise<void> {
  const tags = dialogValue.value.split(/[,，]/).map(tag => tag.trim()).filter(Boolean)
  if (!tags.length) return
  for (const path of selected.value.slice(0, 200)) {
    await updateAssetOnItem(path, { add_tags: tags })
  }
  message.value = `已给 ${selected.value.length} 项加标签`
  closeDialog()
}

const clipboardItems = new Map<string, FileItem>()
function copySelection(op: 'copy' | 'cut'): void {
  if (pasteProgress.value) return
  clipboard.op = op
  clipboard.paths = [...selected.value]
  const chosen = new Set(clipboard.paths)
  clipboardItems.clear()
  for (const item of items.value) if (chosen.has(item.path)) clipboardItems.set(item.path, item)
  message.value = `${op === 'cut' ? '剪切' : '复制'}了 ${clipboard.paths.length} 项，进入目标文件夹后粘贴`
}

async function pasteIntoBrowse(): Promise<void> {
  if (!clipboard.paths.length || !browsePath.value || pasteProgress.value) return
  // (进入目标目录后仍能粘贴，按项报告进度并只重试未完成项)。
  const target = browsePath.value
  const paths = [...clipboard.paths]
  const op = clipboard.op === 'cut' ? 'move' : 'copy'
  const results: Record<string, unknown>[] = []
  const retry: string[] = []
  const progress = reactive({ done: 0, total: paths.length, cancelled: false })
  pasteProgress.value = progress
  try {
    for (const path of paths) {
      if (disposed || progress.cancelled) break
      try {
        const data = await rpc('libraryfs.file.operate', { op, paths: [path], target_dir: target, conflict: 'rename' })
        const item = data.items?.[0] ?? { status: 'failed', message: String(data.error || '未返回操作结果') }
        const source = clipboardItems.get(path)
        if (item.status === 'ok') activity.apply(op, [item], source ? [source] : [])
        results.push(item)
        if (item.status === 'failed') retry.push(path)
      } catch (err) {
        retry.push(path)
        results.push({ status: 'failed', message: String(err) })
      }
      progress.done += 1
    }
    const pending = paths.slice(progress.done)
    const counts = {
      items: results,
      ok: results.filter(item => item.status === 'ok').length,
      skipped: results.filter(item => item.status === 'skipped').length,
      failed: retry.length,
    }
    clipboard.paths = op === 'copy' && !retry.length && !pending.length ? paths : [...retry, ...pending]
    message.value = operationMessage(counts) + (pending.length ? `，已停止，剩余 ${pending.length} 项` : '')
    if (!disposed && mode.value === 'browse' && browsePath.value === target) refreshCurrent()
  } finally {
    pasteProgress.value = null
  }
}

function operationMessage(data: Record<string, any>): string {
  const failed = Number(data.failed || 0)
  const skipped = Number(data.skipped || 0)
  const ok = Number(data.ok || 0)
  const firstFailure = (data.items || []).find((item: Record<string, any>) => item.status === 'failed')
  return `完成 ${ok} 项${skipped ? `，跳过 ${skipped} 项` : ''}${failed ? `，失败 ${failed} 项：${firstFailure?.message || ''}` : ''}`
}

function openDialog(next: DialogKind): void {
  if (next !== 'newCollection') smartSave.value = false
  dialog.value = next
  dialogValue.value = next === 'rename' ? baseName(selected.value[0] || '') : ''
  if (next === 'tagBatch') dialogValue.value = ''
}

function closeDialog(): void {
  dialog.value = null
  dialogValue.value = ''
  smartSave.value = false
}

async function confirmDialog(): Promise<void> {
  const action = dialog.value
  if (!action) return
  if (action === 'tagBatch') {
    await batchTag()
    return
  }
  if (action === 'trash' || action === 'delete') {
    await deleteSelected(action === 'delete')
    closeDialog()
    return
  }
  if (action === 'mkdir' || action === 'newFile') {
    const name = dialogValue.value.trim()
    if (!name) return
    if (name === '.' || name === '..' || /[\\/:*?"<>|]/.test(name)) {
      message.value = '请输入文件名或文件夹名'
      return
    }
    const base = browsePath.value || parentFileLocation(activePath.value)
    if (!base) { message.value = '请先进入一个文件夹'; closeDialog(); return }
    const target = `${base.replace(/[\\/]+$/, '')}\\${name}`
    await operate({ op: action === 'newFile' ? 'touch' : 'mkdir', paths: [target] })
    closeDialog()
    return
  }
  if (action === 'rename') {
    const target = selected.value[0]
    const name = dialogValue.value.trim()
    if (target && name) await operate({ op: 'rename', paths: [target], new_name: name, conflict: 'rename' })
    closeDialog()
    return
  }
  if (action === 'newCollection' || action === 'newCollectionForSelection') {
    const name = dialogValue.value.trim()
    if (!name) return
    const smart = smartSave.value && action === 'newCollection'
    try {
      const data = await rpc('libraryfs.collection.create', {
        name,
        kind: smart ? 'smart' : 'manual',
        query: smart
          ? { ...currentSpec(), kinds: kind.value === 'all' ? [] : [kind.value] }
          : {},
      })
      const collection = data.collection as CollectionEntry | undefined
      await loadCollections()
      if (action === 'newCollectionForSelection' && collection) {
        await addSelectionToCollection(collection.collection_id)
      }
      message.value = smart ? `已保存智能集合「${name}」` : `已创建集合「${name}」`
    } catch (err) {
      message.value = `创建集合失败：${String(err)}`
    }
    smartSave.value = false
    closeDialog()
  }
}

async function deleteSelected(permanent: boolean): Promise<void> {
  if (!selected.value.length) return
  await operate({
    op: permanent ? 'delete' : 'trash',
    paths: [...selected.value],
    confirm: permanent,
  })
}

async function operate(payload: Record<string, unknown>): Promise<void> {
  try {
    const sources = items.value
    const data = await rpc('libraryfs.file.operate', payload)
    activity.apply(String(payload.op), data.items || [], sources)
    message.value = operationMessage(data)
    selected.value = []
    if (String(payload.op || '') !== 'copy' && previewOpen.value) closePreview()
    await refreshCurrent()
    await loadCollections()
  } catch (err) {
    message.value = `操作失败：${String(err)}`
  }
}

function openCollectionPicker(): void {
  if (!selected.value.length) return
  collectionPickerOpen.value = true
}

async function addSelectionToCollection(collectionId: string): Promise<void> {
  try {
    const chosen = new Set(selected.value)
    const files = items.value.filter(item => chosen.has(item.path))
    const data = await rpc('libraryfs.collection.add', {
      collection_id: collectionId,
      paths: [...chosen],
    })
    if (!data.error && data.added === chosen.size) {
      for (const file of files) activity.add(file, 'collect')
    }
    message.value = `已加入集合：${Number(data.added || 0)} 项`
    collectionPickerOpen.value = false
    await loadCollections()
  } catch (err) {
    message.value = `加入集合失败：${String(err)}`
  }
}

async function saveSmartCollection(): Promise<void> {
  if (!query.value.trim() && !kindFiltered.value && !advancedFiltered.value) return
  smartSave.value = true
  openDialog('newCollection')
}

async function openActive(): Promise<void> {
  if (!activePath.value || previewLoading.value || preview.value?.missing) return
  try {
    const source = preview.value
    const result = await rpc('libraryfs.open', { path: activePath.value, ...(officeFile.value ? { editor: 'office' } : {}) })
    if (result.error) throw new Error(String(result.error))
    activity.add(source, 'open')
  } catch (err) {
    message.value = `打开失败：${String(err)}`
  }
}

function openFullPreview(): void {
  const path = preview.value?.path
  if (!path) return
  const directory = parentFileLocation(path)
  if (directory) openInLightbox(filePreviewTarget(path, { workRoot: directory }))
}

function openOfficePreview(event: MouseEvent): void {
  officeTrigger = event.currentTarget as HTMLElement
  officeOpen.value = true
  void nextTick(() => officeClose.value?.focus())
}

function closeOfficePreview(): void {
  officeOpen.value = false
  officeTrigger?.focus()
  officeTrigger = null
}

function openPdfRanges(): PreviewRangeReader {
  const file = preview.value
  if (!file) throw new Error(t('文件不存在'))
  return createPreviewRangeReader(props.transport, `/library/raw?path=${encodeURIComponent(file.path)}`, file.size)
}

async function loadOfficePreview(path: string, request: number): Promise<void> {
  try {
    const data = await rpc<{ id?: string; size?: number; error?: string }>('libraryfs.office.preview', { path })
    if (disposed || request !== previewRequest) return
    if (data.id && data.size) officePdf.value = { id: data.id, size: data.size }
    else officeError.value = data.error || ''
  } catch (error) {
    if (!disposed && request === previewRequest) officeError.value = error instanceof Error ? error.message : String(error)
  } finally {
    if (!disposed && request === previewRequest) officeLoading.value = false
  }
}

function openOfficeRanges(): PreviewRangeReader {
  const pdf = officePdf.value
  if (!pdf) throw new Error(t('预览已过期'))
  return createPreviewRangeReader(props.transport, `/library/office/${encodeURIComponent(pdf.id)}.pdf`, pdf.size)
}

function refreshOfficeOnFocus(): void {
  if (atHome.value) void loadRoots()
  if (previewOpen.value && officePdf.value && !officeLoading.value && preview.value) {
    void loadOfficePreview(preview.value.path, previewRequest)
  }
}

async function revealActive(): Promise<void> {
  if (!activePath.value || previewLoading.value || preview.value?.missing) return
  try {
    const source = preview.value
    const result = await rpc('libraryfs.reveal', { path: activePath.value })
    if (result.error) throw new Error(String(result.error))
    activity.add(source, 'reveal')
  } catch (err) {
    message.value = `定位失败：${String(err)}`
  }
}

watch(() => selected.value.length, (length) => {
  if (length === 1) activePath.value = selected.value[0]
})

async function openRequestedFile(path: string): Promise<void> {
  const navigation = searchToken
  const previewIntent = previewRequest
  const isCurrent = (token: number) => !disposed && token === searchToken && previewIntent === previewRequest
  try {
    const data = await rpc('libraryfs.stat', { path })
    if (!isCurrent(navigation)) return
    if (data.error || !data.item?.path) throw new Error(String(data.error || '文件不存在'))
    const item = data.item as FileItem
    const token = await loadBrowse(item.is_dir ? item.path : item.directory)
    // A retired directory response must not start a new preview and replace a later choice.
    if (!item.is_dir && isCurrent(token)) await openPreview(item)
  } catch (err) {
    if (isCurrent(navigation)) error.value = String(err)
  }
}

onMounted(() => {
  document.addEventListener('pointerdown', dismissOutside)
  window.addEventListener('focus', refreshOfficeOnFocus)
  void loadCollections()
  showHome(false)
  if (props.requestedFile) void openRequestedFile(props.requestedFile)
})

onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', dismissOutside)
  window.removeEventListener('focus', refreshOfficeOnFocus)
  disposed = true
  iconObserver?.disconnect()
  beginNavigation()
  clearTimeout(officeTimer)
  if (searchTimer) window.clearTimeout(searchTimer)
  if (thumbTimer) window.clearTimeout(thumbTimer)
})
</script>

<style scoped>
.library-local-files {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  min-height: 0;
  height: 100%;
  color: var(--theme-main-text, var(--text));
  container-type: inline-size;
}

.lf-search-notice {
  font-size: 12px;
  padding-inline: 6px;
  line-height: 1.5;
  color: color-mix(in srgb, var(--theme-main-text, var(--text)) 72%, transparent);
}
.lf-statusbar { flex-wrap: wrap; }
.lf-banner {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius, 10px);
  background: color-mix(in srgb, var(--theme-main-text, var(--text)) 5%, transparent);
  font-size: 12px;
}
.lf-banner-copy { display: flex; flex-wrap: wrap; gap: var(--space-2); align-items: baseline; min-width: 0; }
.lf-banner-copy strong { font-weight: 600; }
.lf-banner-copy span { color: color-mix(in srgb, var(--theme-main-text, var(--text)) 60%, transparent); }

.lf-top { display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; }
.lf-search {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex: 1 1 360px;
  min-width: 220px;
  padding: 0 var(--space-2);
  border-radius: 999px;
  background: var(--theme-main-soft-background);
  border: 1px solid var(--theme-main-border);
}
.lf-search:focus-within { border-color: var(--library-selection-edge); }
.lf-search-icon { width: 16px; height: 16px; flex: 0 0 auto; opacity: .6; }
.lf-search-icon svg { width: 100%; height: 100%; }
.lf-search input {
  flex: 1 1 auto;
  min-width: 0;
  border: 0;
  background: transparent;
  padding: var(--space-2) 0;
  font-size: 13px;
}
.lf-search input:focus { outline: none; }
.lf-search input::placeholder { color: color-mix(in srgb, var(--theme-main-text) 65%, transparent); }
.lf-clear { width: 22px; height: 22px; border-radius: 50%; font-size: 15px; line-height: 1; opacity: .6; }
.lf-clear:hover { background: color-mix(in srgb, var(--theme-main-text, var(--text)) 8%, transparent); opacity: 1; }

.lf-scope, .lf-view-switch { display: inline-flex; padding: 2px; gap: 2px; border-radius: 999px; background: color-mix(in srgb, var(--theme-main-text, var(--text)) 5%, transparent); }
.lf-scope-btn, .lf-view-switch button {
  padding: 4px 10px;
  border: 0;
  border-radius: 999px;
  background: transparent;
  font-size: 12px;
  color: color-mix(in srgb, var(--theme-main-text, var(--text)) 70%, transparent);
  white-space: nowrap;
}
.lf-view-switch button { display: grid; place-items: center; min-width: var(--interaction-height-sm); min-height: var(--interaction-height-sm); padding: 0; }
.lf-scope-btn:disabled { opacity: .4; cursor: default; }

.lf-filter-row { display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; }
.lf-advanced { display: flex; align-items: end; flex-wrap: wrap; gap: var(--space-2); padding: var(--space-2); background: var(--theme-main-soft-background); border-radius: var(--radius-sm); }
.lf-chips { display: flex; gap: 4px; flex-wrap: wrap; }
.lf-chip { padding: 3px 9px; border: 0; border-radius: 999px; font-size: 12px; line-height: 1.5; white-space: nowrap; background: transparent; color: color-mix(in srgb, var(--theme-main-text, var(--text)) 66%, transparent); }
.lf-chip:hover { background: color-mix(in srgb, var(--theme-main-text, var(--text)) 6%, transparent); }
.lf-filter-spacer { flex: 1 1 auto; }
.lf-sort { width: 106px; }
.lf-duplicate-select { min-width: 118px; }

.lf-shell { position: relative; display: grid; grid-template-columns: minmax(138px, 15%) minmax(0, 1fr); grid-template-rows: minmax(0, 1fr); gap: var(--space-3); flex: 1 1 auto; min-height: 0; }
.lf-shell.has-preview { grid-template-columns: minmax(138px, 15%) minmax(0, 1fr) clamp(284px, 33%, 480px); }

.lf-rail { display: flex; flex-direction: column; gap: var(--space-3); overflow: auto; padding-inline-end: var(--space-2); border-inline-end: 1px solid var(--theme-main-border); }
.lf-rail-section { display: flex; flex-direction: column; gap: 1px; }
.lf-rail-section h3 { margin: 0 0 4px; font-size: 11px; font-weight: 600; letter-spacing: .04em; color: color-mix(in srgb, var(--theme-main-text, var(--text)) 45%, transparent); display: flex; align-items: center; justify-content: space-between; }
.lf-rail-heading { text-transform: none; }
.lf-rail-item {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 5px 7px;
  border-radius: 7px;
  border: 0;
  background: transparent;
  font-size: 12px;
  text-align: left;
  color: color-mix(in srgb, var(--theme-main-text, var(--text)) 72%, transparent);
  min-width: 0;
}
.lf-rail-item:hover { background: color-mix(in srgb, var(--theme-main-text, var(--text)) 6%, transparent); color: var(--theme-main-text, var(--text)); }
.lf-rail-icon { width: 14px; text-align: center; opacity: .55; flex: 0 0 auto; }
.lf-rail-label { flex: 1 1 auto; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.lf-rail-count { font-size: 10px; opacity: .5; font-variant-numeric: tabular-nums; }
.lf-rail-empty { margin: 2px 7px; font-size: 11px; line-height: 1.5; color: color-mix(in srgb, var(--theme-main-text, var(--text)) 45%, transparent); }

.lf-rail-icon[data-file-icon] { width: 17px; height: 17px; opacity: 1; }
.lf-home-crumb { flex: 1 1 auto; font-size: 12px; color: color-mix(in srgb, var(--theme-main-text, var(--text)) 74%, transparent); }
.lf-home { padding: 5px 6px 10px; }
.lf-home .lf-item { padding: 7px 10px; gap: 11px; }
.lf-home .lf-item-name { font-size: 13px; }
.lf-home .lf-item-dir { font-size: 11px; opacity: .64; color: inherit; }
.lf-home .lf-activity { color: color-mix(in srgb, var(--theme-main-text, var(--text)) 65%, transparent); gap: 6px; }
.lf-main { display: flex; flex-direction: column; min-width: 0; min-height: 0; gap: var(--space-2); }
.lf-browse-bar { display: flex; align-items: center; gap: var(--space-2); min-width: 0; }
.lf-nav { display: flex; gap: 2px; flex: 0 0 auto; }
.lf-icon-btn { min-width: 26px; height: 26px; padding: 0 6px; border: 0; border-radius: 6px; font-size: 14px; line-height: 1; color: inherit; opacity: .7; background: transparent; }
.lf-icon-btn svg { width: 14px; height: 14px; display: block; }
.lf-icon-btn:hover { background: color-mix(in srgb, var(--theme-main-text, var(--text)) 8%, transparent); opacity: 1; }
.lf-icon-btn:disabled { opacity: .25; cursor: default; }
.lf-disk-root[aria-current='location'] { opacity: 1; }
.lf-crumbs { display: flex; align-items: center; gap: 2px; min-width: 0; overflow: auto hidden; flex: 1 1 auto; }
.lf-crumb { font-size: 12px; padding: 2px 4px; border: 0; border-radius: 5px; background: transparent; color: color-mix(in srgb, var(--theme-main-text, var(--text)) 58%, transparent); white-space: nowrap; }
button.lf-crumb:hover { background: color-mix(in srgb, var(--theme-main-text, var(--text)) var(--alpha-hover), transparent); }
.lf-crumb.current { color: var(--theme-main-text, var(--text)); }
.lf-crumb-sep { font-size: 11px; opacity: .3; }
.lf-path-input { flex: 1 1 0; min-width: 0; font-size: 12px; padding: 4px 7px; border-radius: var(--radius-sm); }

.lf-toolbar { display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; min-height: 24px; }
.lf-rail-toggle { display: none; }
.lf-result-summary { font-size: 11px; color: color-mix(in srgb, var(--theme-main-text, var(--text)) 55%, transparent); font-variant-numeric: tabular-nums; }
.lf-result-summary .lf-chip { display: inline-flex; align-items: center; gap: var(--space-1); margin-inline-start: var(--space-2); }
.lf-selection { font-size: 11px; color: var(--theme-main-text); white-space: nowrap; }
.lf-actions { display: flex; gap: 4px; flex-wrap: wrap; margin-left: auto; }
.lf-batchbar {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-wrap: wrap;
  padding: 3px 6px;
  border-radius: 8px;
  background: color-mix(in srgb, var(--library-neutral-ink) var(--alpha-hover), transparent);
}
.lf-btn { padding: 4px 9px; border: 0; border-radius: 7px; font-size: 12px; background: color-mix(in srgb, var(--theme-main-text, var(--text)) 8%, transparent); }
.lf-btn:hover { background: color-mix(in srgb, var(--theme-main-text, var(--text)) 13%, transparent); }
.lf-btn:disabled { opacity: .35; cursor: default; }
.lf-btn-quiet { background: transparent; color: color-mix(in srgb, var(--theme-main-text, var(--text)) 68%, transparent); }
.lf-btn-danger { background: color-mix(in srgb, var(--red, #d9534f) 16%, transparent); color: var(--red, #d9534f); }

.lf-error { display: flex; align-items: center; gap: var(--space-2); padding: 6px 8px; border-radius: 7px; font-size: 12px; background: color-mix(in srgb, var(--red, #d9534f) 9%, transparent); color: var(--red, #d9534f); }

.lf-results { flex: 1 1 auto; overflow: auto; min-height: 0; padding-right: 2px; }
.lf-results-virtual .lf-item { box-sizing: border-box; height: var(--lf-row-height); padding-block: 4px; }
.lf-details-header { display: grid; grid-template-columns: minmax(0, 1fr) 6rem 6rem 8rem; gap: var(--space-2); padding-inline: var(--space-2); color: color-mix(in srgb, var(--theme-main-text) 60%, transparent); font-size: .8rem; }
.lf-results-details .lf-item-meta { display: grid; grid-template-columns: 6rem 6rem; gap: var(--space-2); }
.lf-results-details :is(.lf-size, .lf-date) { text-align: left; }
.lf-results-details .lf-item-marks { width: 8rem; overflow: hidden; }
.lf-loading, .lf-empty { padding: var(--space-4); text-align: center; font-size: 12px; color: color-mix(in srgb, var(--theme-main-text, var(--text)) 72%, transparent); }
.lf-loading { display: flex; align-items: center; justify-content: center; gap: 6px; }
.lf-loading-inline { padding: var(--space-3); }

.lf-item { display: flex; align-items: center; gap: var(--space-2); padding: 5px 7px; border-radius: 7px; cursor: default; min-width: 0; }
.lf-item:hover { background: color-mix(in srgb, var(--theme-main-text, var(--text)) 5%, transparent); }
.lf-item.missing { opacity: .55; }

/* (列表内的连续选中行共用外框，分组标题与未选行隔开外框)。 */
.lf-results:is(.lf-results-list, .lf-results-details) > :is(.lf-item.selected + .lf-item.selected, .lf-item.selected:has(+ .lf-item.selected)) {
  position: relative;
  overflow: clip;
  box-shadow: none;
}
.lf-results:is(.lf-results-list, .lf-results-details) > .lf-item.selected + .lf-item.selected {
  --lf-frame-start: calc(-1 * var(--library-selection-width));
  border-start-start-radius: 0;
  border-start-end-radius: 0;
}
.lf-results:is(.lf-results-list, .lf-results-details) > .lf-item.selected:has(+ .lf-item.selected) {
  --lf-frame-end: calc(-1 * var(--library-selection-width));
  border-end-start-radius: 0;
  border-end-end-radius: 0;
}
.lf-results:is(.lf-results-list, .lf-results-details) > :is(.lf-item.selected + .lf-item.selected, .lf-item.selected:has(+ .lf-item.selected))::before {
  content: '';
  position: absolute;
  pointer-events: none;
  inset-inline: 0;
  inset-block: var(--lf-frame-start, 0px) var(--lf-frame-end, 0px);
  border-radius: inherit;
  box-shadow: inset 0 0 0 var(--library-selection-width) var(--library-selection-edge);
}
.lf-results:is(.lf-results-list, .lf-results-details) > .lf-item.selected + .lf-item.selected::after {
  content: '';
  position: absolute;
  pointer-events: none;
  inset-inline: var(--library-selection-width);
  inset-block-start: 0;
  block-size: 0.5px;
  background: var(--library-selection-edge);
}

.lf-thumb { width: 34px; height: 34px; flex: 0 0 auto; border-radius: 6px; display: flex; align-items: center; justify-content: center; overflow: hidden; }
.lf-thumb img { width: 100%; height: 100%; object-fit: cover; }
.lf-thumb svg { color: color-mix(in srgb, var(--theme-main-text) 72%, transparent); }
.lf-item-main { display: flex; flex-direction: column; min-width: 0; flex: 1 1 auto; }
.lf-item-name { font-size: 12.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.lf-item-dir { font-size: 10.5px; color: color-mix(in srgb, var(--theme-main-text, var(--text)) 45%, transparent); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.lf-item-meta { display: flex; gap: var(--space-3); font-size: 11px; color: color-mix(in srgb, var(--theme-main-text, var(--text)) 48%, transparent); font-variant-numeric: tabular-nums; }
.lf-size { min-width: 52px; text-align: right; }
.lf-date { min-width: 70px; text-align: right; }
.lf-item-marks { display: flex; gap: 3px; align-items: center; flex: 0 0 auto; }
.lf-mark { font-size: 10px; padding: 1px 5px; border-radius: 999px; background: color-mix(in srgb, var(--theme-main-text, var(--text)) 7%, transparent); color: color-mix(in srgb, var(--theme-main-text, var(--text)) 62%, transparent); }
.lf-mark.favorite { color: var(--orange, #d99a2b); background: color-mix(in srgb, var(--orange, #d99a2b) 12%, transparent); }
.lf-mark.rating { color: var(--orange, #d99a2b); }
.lf-mark.offline { color: var(--red, #d9534f); }

.lf-results-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(132px, 1fr)); gap: var(--space-2); align-content: start; }
.lf-results-grid .lf-item { flex-direction: column; align-items: stretch; padding: 6px; gap: 4px; }
.lf-results-grid .lf-thumb { width: 100%; height: 82px; }
.lf-results-grid .lf-item-dir, .lf-results-grid .lf-item-meta { display: none; }
.lf-results-grid .lf-item-name { font-size: 12px; text-align: center; }
.lf-results-grid .lf-item-marks { justify-content: center; }
.lf-results-grid .lf-item-marks:empty { display: none; }

.lf-results-waterfall { columns: 4 180px; column-gap: var(--space-2); }
.lf-results-waterfall .lf-item { break-inside: avoid; flex-direction: column; align-items: stretch; padding: 4px; margin-bottom: var(--space-2); background: color-mix(in srgb, var(--theme-main-text, var(--text)) 4%, transparent); }
.lf-results-waterfall .lf-thumb { width: 100%; height: auto; min-height: 90px; max-height: 320px; }
.lf-results-waterfall .lf-thumb img { height: auto; max-height: 320px; object-fit: cover; }
.lf-thumb img.lf-native-icon { width: 28px; height: 28px; object-fit: contain; }
:is(.lf-results-grid, .lf-results-waterfall) .lf-thumb :is(svg[data-file-icon], img.lf-native-icon) { width: 58px; height: 58px; object-fit: contain; }
.lf-results-waterfall .lf-thumb:has(svg[data-file-icon]) { min-height: 108px; }
.lf-results-waterfall .lf-item-dir, .lf-results-waterfall .lf-item-meta { display: none; }
.lf-results-waterfall .lf-item-name { font-size: 12px; padding: 2px 2px 0; text-align: center; }

.lf-preview { display: flex; flex-direction: column; min-width: 0; min-height: 0; padding: var(--space-3); border: 1px solid var(--theme-main-border); border-radius: var(--radius); background: var(--theme-main-soft-background); }
.lf-preview-head { display: flex; align-items: flex-start; gap: var(--space-2); padding-bottom: var(--space-2); }
.lf-preview-title { display: flex; flex-direction: column; min-width: 0; flex: 1 1 auto; }
.lf-preview-title h3 { margin: 0; font-size: 1.0625rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.lf-preview-icon { color: color-mix(in srgb, var(--theme-main-text) 66%, transparent); flex: 0 0 auto; margin-top: var(--space-1); }
.lf-preview-title span { font-size: 10.5px; color: color-mix(in srgb, var(--theme-main-text, var(--text)) 48%, transparent); }
.lf-preview-actions { display: flex; gap: 2px; flex: 0 0 auto; }
.lf-preview-body { flex: 1 1 auto; min-height: 120px; overflow: auto; display: flex; flex-direction: column; justify-content: center; }
.lf-preview-body:has(.lf-structured-preview, .lf-text) { justify-content: flex-start; }
.lf-asset summary { cursor: pointer; padding-block: var(--space-2); }
.lf-asset summary svg { vertical-align: middle; margin-inline-end: var(--space-1); }
.lf-asset-fields { display: flex; flex-direction: column; gap: var(--space-2); }
.lf-pdf-viewer { flex: 1 1 auto; }
.lf-format-card { display: grid; justify-items: center; gap: var(--space-3); padding: var(--space-5); text-align: center; }
.lf-format-card p { margin: 0; }
.lf-format-card :is(svg, small) { color: color-mix(in srgb, var(--theme-main-text) 65%, transparent); }
.lf-structured-preview { overflow: auto; border: 1px solid var(--theme-main-border); border-radius: var(--radius-sm); }
.lf-structured-preview table { border-collapse: collapse; font-size: .82rem; }
.lf-structured-preview :is(th, td) { padding: var(--space-2); max-width: 18rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; border-bottom: 1px solid var(--theme-main-border); text-align: left; }
.lf-structured-preview th { position: sticky; left: 0; color: color-mix(in srgb, var(--theme-main-text) 62%, transparent); background: var(--theme-main-solid); font-variant-numeric: tabular-nums; }
.lf-structured-preview tr:nth-child(even) td { background: var(--theme-main-soft-background); }
.lf-structured-preview ul { list-style: none; margin: 0; padding: var(--space-2); }
.lf-structured-preview li { display: flex; align-items: center; gap: var(--space-2); padding: var(--space-2); }
.lf-structured-preview li:nth-child(even) { background: var(--theme-main-soft-background); }
.lf-structured-preview li span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1 1 auto; }
.lf-structured-preview li :is(svg, small) { flex: 0 0 auto; color: color-mix(in srgb, var(--theme-main-text) 65%, transparent); }
.lf-office-overlay { position: fixed; inset: 0; z-index: var(--z-modal); display: grid; place-items: center; background: color-mix(in srgb, var(--theme-backdrop-text) 20%, transparent); }
.lf-office-dialog { width: min(92vw, 76rem); height: min(90vh, 60rem); min-height: 0; display: flex; flex-direction: column; padding: var(--space-2); border-radius: var(--radius-lg); box-shadow: var(--shadow-lg); border: 1px solid var(--theme-main-border); background: var(--theme-main-background); color: var(--theme-main-text); }
.lf-office-close { align-self: flex-end; margin-bottom: var(--space-1); }
.lf-office-dialog :deep(.split-preview) { flex: 1 1 0; min-height: 0; }
.lf-office-pdf { flex: 1 1 0; min-height: 0; }
.lf-image-stage { position: relative; display: flex; align-items: center; justify-content: center; min-height: 160px; overflow: hidden; }
.lf-image-stage img { max-width: 100%; max-height: 100%; transition: transform var(--dur-fast, .18s) var(--ease-out, ease-out); transform-origin: center; }
.lf-image-tools { position: absolute; bottom: 4px; left: 50%; transform: translateX(-50%); display: flex; gap: 4px; align-items: center; padding: 3px 6px; border-radius: 999px; background: color-mix(in srgb, var(--theme-main-background, var(--bg)) 80%, transparent); font-size: 10px; backdrop-filter: blur(8px); }
.lf-media video, .lf-media audio { width: 100%; max-height: 320px; }
.lf-media.lf-audio { padding: var(--space-3) 0; }
.lf-pdf { width: 100%; height: 360px; border: 0; border-radius: 8px; background: color-mix(in srgb, var(--theme-main-text, var(--text)) 4%, transparent); }
.lf-text { margin: 0; padding: var(--space-2); font-size: 11px; line-height: 1.5; white-space: pre-wrap; word-break: break-word; max-height: 360px; overflow: auto; border-radius: 8px; background: color-mix(in srgb, var(--theme-main-text, var(--text)) 4%, transparent); font-family: var(--font-mono, ui-monospace, monospace); }
.lf-folder-info { display: flex; flex-direction: column; align-items: center; gap: var(--space-2); font-size: 12px; }

.lf-asset { display: flex; flex-direction: column; gap: 6px; padding-top: var(--space-2); border-top: 1px solid color-mix(in srgb, var(--theme-main-text, var(--text)) 8%, transparent); }
.lf-asset-row { display: flex; align-items: center; gap: var(--space-2); }
.lf-stars { display: flex; gap: 1px; }
.lf-star { font-size: 15px; line-height: 1; color: color-mix(in srgb, var(--theme-main-text, var(--text)) 24%, transparent); padding: 0 1px; border: 0; background: transparent; }
.lf-star.on { color: var(--orange, #d99a2b); }
.lf-star:first-child { font-size: 17px; margin-right: 4px; }
.lf-asset-hint { font-size: 10.5px; color: color-mix(in srgb, var(--theme-main-text, var(--text)) 45%, transparent); margin-left: auto; }
.lf-field { display: flex; flex-direction: column; gap: 2px; font-size: 10.5px; color: color-mix(in srgb, var(--theme-main-text, var(--text)) 50%, transparent); }
.lf-field input, .lf-field textarea { font-size: 11.5px; padding: 4px 6px; border-radius: 6px; }
.lf-tags { display: flex; flex-wrap: wrap; gap: 4px; align-items: center; }
.lf-tag { display: inline-flex; align-items: center; gap: 2px; font-size: 10.5px; padding: 2px 6px; border-radius: 999px; background: var(--library-selection-fill); }
.lf-tag button { font-size: 12px; line-height: 1; opacity: .6; }
.lf-tag-input { flex: 1 1 100px; min-width: 90px; font-size: 11px; padding: 3px 6px; border-radius: 999px; }
.lf-relink { display: flex; flex-direction: column; gap: 4px; font-size: 10.5px; color: var(--orange, #d99a2b); }
.lf-relink-row { display: flex; gap: 4px; }
.lf-relink-row input { flex: 1 1 auto; font-size: 11px; padding: 3px 6px; }
.lf-asset-footer { display: flex; align-items: center; gap: var(--space-2); }
.lf-link-danger { font-size: 10.5px; color: color-mix(in srgb, var(--red, #d9534f) 80%, transparent); }
.lf-hint { margin: 4px 0 0; font-size: 11px; opacity: .7; }
.lf-duplicate-group { display: flex; justify-content: space-between; align-items: center; gap: var(--space-2); padding-inline: var(--space-2); border-top: 1px solid var(--theme-main-border); }

.lf-statusbar { display: flex; align-items: center; gap: var(--space-2); padding-top: 2px; font-size: 10.5px; color: color-mix(in srgb, var(--theme-main-text, var(--text)) 45%, transparent); min-height: 18px; }
.lf-engine { display: inline-flex; align-items: center; gap: 4px; }
.lf-engine-dot { width: 6px; height: 6px; border-radius: 50%; background: var(--green, #4caf50); }
.lf-engine[data-state='not_running'] .lf-engine-dot, .lf-engine[data-state='missing_cli'] .lf-engine-dot, .lf-engine[data-state='not_installed'] .lf-engine-dot, .lf-engine[data-state='incompatible'] .lf-engine-dot, .lf-engine[data-state='error'] .lf-engine-dot { background: var(--orange, #d99a2b); }
.lf-status-spacer { flex: 1 1 auto; }
.lf-message { color: color-mix(in srgb, var(--theme-main-text, var(--text)) 62%, transparent); max-width: 60%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.lf-clipboard { font-variant-numeric: tabular-nums; }

/* (全屏预览按窗口顶栏的实际高度让位，关闭按钮留在预览内)。 */
.lf-fullscreen {
  position: fixed;
  inset: max(var(--titlebar-offset, 0px), var(--window-corner-height, 0px)) 0 var(--shell-bottom-inset, 0px);
  z-index: var(--z-fullscreen);
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--theme-main-solid);
}
.lf-fullscreen-image { width: min(94vw, 96rem); height: 100%; }
.lf-fullscreen-close {
  position: absolute;
  inset-block-start: var(--space-3);
  inset-inline-end: var(--space-4);
  width: var(--interaction-height);
  height: var(--interaction-height);
  display: grid;
  place-items: center;
  padding: 0;
  border: 1px solid var(--theme-main-border);
  border-radius: var(--radius-sm);
  background: var(--theme-main-solid);
  color: var(--theme-main-text);
}
.lf-fullscreen-close:hover {
  background: color-mix(in srgb, var(--library-neutral-ink) var(--alpha-hover), var(--theme-main-solid));
}
.lf-fullscreen-nav { position: absolute; top: 50%; transform: translateY(-50%); color: var(--theme-main-text); font-size: 2.5rem; opacity: .55; padding: var(--space-3); }
.lf-fullscreen-nav:hover { opacity: 1; }
.lf-fullscreen-nav.prev { left: 12px; }
.lf-fullscreen-nav.next { right: 12px; }

.lf-popover, .lf-dialog-backdrop { position: fixed; inset: 0; z-index: 55; display: flex; align-items: center; justify-content: center; background: rgb(0 0 0 / 28%); }
.lf-popover-card, .lf-dialog { width: min(360px, 88vw); max-height: 70vh; overflow: auto; padding: var(--space-3); border-radius: 12px; background: var(--theme-main-background, var(--bg)); border: 1px solid color-mix(in srgb, var(--theme-main-text, var(--text)) 12%, transparent); box-shadow: 0 18px 50px rgb(0 0 0 / 22%); display: flex; flex-direction: column; gap: 4px; }
.lf-popover-card h3, .lf-dialog h3 { margin: 0 0 var(--space-2); font-size: 13px; }
.lf-popover-item { display: flex; justify-content: space-between; gap: var(--space-2); padding: 6px 8px; border-radius: 7px; font-size: 12px; text-align: left; }
.lf-popover-item:hover { background: color-mix(in srgb, var(--theme-main-text, var(--text)) 7%, transparent); }
.lf-popover-item span { opacity: .45; font-size: 10px; }
.lf-dialog-copy { margin: 0 0 var(--space-2); font-size: 12px; line-height: 1.5; color: color-mix(in srgb, var(--theme-main-text, var(--text)) 64%, transparent); }
.lf-dialog-copy.lf-danger { color: var(--red, #d9534f); }
.lf-dialog-input { font-size: 12px; padding: 6px 8px; border-radius: 7px; }
.lf-dialog-actions { display: flex; justify-content: flex-end; gap: var(--space-2); margin-top: var(--space-2); }

/* (按实际面板宽度组织导航、结果和预览，窄分屏里不叠成上下两块)。 */
@container (max-width: 1050px) {
  .lf-item-meta { display: none; }
}
@container (max-width: 820px) {
  .lf-shell, .lf-shell.has-preview { grid-template-columns: minmax(0, 1fr); }
  .lf-rail-toggle { display: inline-flex; align-items: center; gap: var(--space-1); }
  .lf-preview {
    position: absolute; inset: 0 0 0 auto; width: min(380px, 100%); box-sizing: border-box;
    z-index: 2; background: var(--theme-main-solid); box-shadow: var(--shadow-lg);
  }
  .lf-rail {
    display: none; position: absolute; inset: var(--interaction-height) auto 0 0;
    width: min(220px, 100%); z-index: 3; padding: var(--space-3); box-sizing: border-box;
    border-radius: var(--radius); background: var(--theme-main-solid);
    border: 1px solid var(--theme-main-border); box-shadow: var(--shadow-lg);
  }
  .lf-rail.open { display: flex; }
}
@container (max-width: 720px) {
  .lf-search { flex-basis: 100%; }
  .lf-scope-btn { padding: 4px 8px; }
  .lf-view-switch button { padding: 4px 7px; }
  .lf-results-waterfall { columns: 2 140px; }
}
/* Main and split views share a single file toolbar. */
.lf-tools {
  position: relative;
  color: var(--theme-main-text);
  --text: var(--theme-main-text);
}
.lf-capsule, .lf-search, .lf-batchbar {
  display: flex;
  align-items: center;
  gap: 2px;
  border-radius: 999px;
  padding: 3px;
}
.lf-capsule > button, .lf-batchbar > button, .lf-path > button, .lf-clear {
  display: inline-flex;
  justify-content: center;
  align-items: center;
  gap: 5px;
  height: 32px;
  padding: 0 10px;
  background: transparent;
  border: 0;
  border-radius: 999px;
  font-size: 12px;
  color: inherit;
  white-space: nowrap;
}
.lf-tools button:disabled { opacity: .4; cursor: default; }
.lf-capsule > button:enabled:not(.active):hover, .lf-dock button:hover, .lf-more button:enabled:hover {
  background: color-mix(in srgb, currentColor 7%, transparent);
}
.lf-capsule > button.active:enabled { background: var(--theme-main-text); color: var(--theme-raised-face, var(--theme-main-solid)); }
.lf-panel {
  position: absolute;
  right: 0;
  top: calc(100% + 8px);
  z-index: 48;
  display: grid;
  gap: 12px;
  padding: 16px;
  width: min(380px, 100vw - 36px);
  max-width: 100%;
  max-height: min(70vh, 440px);
  overflow: auto;
  border: 1px solid color-mix(in srgb, var(--theme-main-text) 18%, transparent);
  border-radius: 18px;
  background: var(--theme-main-solid);
}
.lf-panel h3 { margin: 0; font-size: 12px; font-weight: 500; }
.lf-panel-line, .lf-path { display: flex; align-items: center; justify-content: space-between; gap: 6px; }
.lf-reset { background: transparent; color: inherit; font-size: 12px; }
.lf-more { width: min(238px, 100vw - 36px); gap: 2px; padding: 10px; }
.lf-more > button { text-align: left; border-radius: 7px; padding: 8px; font-size: 13px; color: inherit; background: transparent; }
.lf-path { border-radius: 999px; padding-inline-start: 12px; margin-bottom: 5px; }
.lf-path-input { min-width: 0; width: 100%; color: inherit; font-size: 12px; border: 0; background: transparent; }

.lf-batchbar > .lf-trash { color: var(--red); }
.lf-search { border: 1px solid transparent; cursor: text; }
.lf-search input { flex: 1; min-width: 0; font-size: 13px; padding: 0; border: 0; background: transparent; }
.lf-search input:focus { outline: none; }
.lf-search input::-webkit-search-cancel-button { display: none; }
.lf-clear { width: 32px; padding: 0; }
.lf-panel .lf-chips { gap: 2px; padding: 2px; border-radius: 14px; }
.lf-panel .lf-chip { padding: 4px 8px; }
.lf-panel .lf-sort { color: var(--theme-main-text); background: var(--theme-main-solid); }
.lf-panel .lf-sort option { color: var(--theme-main-text); background: var(--theme-main-solid); }
.lf-panel .lf-scope-btn:disabled { opacity: .45; }
.lf-panel .lf-view-switch, .lf-panel .lf-scope, .lf-panel .lf-chips { flex: none; min-width: 0; }
/* Header slot #2 never moves or grows when search gives way to actions.
   In a narrow split, keep every action reachable by scrolling or tabbing. */
.lf-tools { display: flex; align-items: center; gap: 10px; min-width: 0; flex: 1; }
.lf-tools .lf-dock { flex: 1; min-width: 0; }
.lf-dock > * { min-height: 40px; height: 40px; }
.lf-dock .lf-search { padding: 0 12px; gap: 8px; }
.lf-dock .lf-batchbar { overflow-x: auto; scrollbar-width: none; padding-inline: 6px; gap: 2px; }
.lf-dock .lf-batchbar > button { flex: 1 0 auto; padding: 0 6px; height: 34px; gap: 4px; font-size: 12px; }
.lf-batchbar > button span { color: inherit; font: inherit; margin: 0; }
.lf-batchbar > button svg { width: 16px; height: 16px; }
.lf-batchbar > span { color: inherit; margin: 0 5px; font: inherit; font-size: 12px; white-space: nowrap; }
.lf-capsule { flex: none; height: 40px; }
.lf-tools .lf-capsule > button { width: auto; padding: 0 12px; height: 34px; }
.lf-tools .lf-capsule > button span { color: inherit; font: inherit; margin: 0; }
.lf-location-menu { min-width: 0; }
.lf-location-menu > .lf-location { display: flex; gap: 6px; align-items: center; max-width: 100%; color: inherit; background: transparent; padding: 0; }
.lf-location > span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.lf-location > svg { flex: none; }
.lf-location-menu .lf-more { top: 36px; left: 0; right: auto; max-width: 100%; }
.lf-main { position: relative; }
.lf-rail-close { display: none; }
.lf-tools .lf-search input { color: var(--theme-main-text); }
.lf-tools .lf-search input::placeholder { color: color-mix(in srgb, var(--theme-main-text) 62%, transparent); }
.lf-panel .lf-path { min-width: 0; }
.lf-panel .lf-crumbs { max-width: 100%; }
.lf-panel { grid-template-columns: minmax(0, 1fr); }
.lf-panel .lf-statusbar { margin: 4px 6px; flex-wrap: wrap; }
.lf-panel .lf-statusbar span { color: inherit; font: inherit; }
.lf-capsule, .lf-search, .lf-batchbar, .lf-panel { box-sizing: border-box; }
.lf-tools .lf-filter-panel { max-width: min(380px, 100vw - 36px); }
.lf-filter-panel .lf-chips { max-width: 100%; }
.lf-tools { container: file-tools / inline-size; }
@container file-tools (max-width: 755px) {
  .lf-dock .lf-batchbar > button span { display: none; }
  .lf-dock .lf-batchbar > button { min-width: 30px; }
}
@container file-tools (max-width: 490px) {
  .lf-tools .lf-capsule > button span { display: none; }
  .lf-tools .lf-capsule > button { width: 30px; padding: 0; }
  .lf-dock .lf-search { padding-inline: 8px; gap: 5px; }
  .lf-dock .lf-search > svg { flex: none; width: 15px; }
  .lf-dock .lf-search input { width: 100%; }
  .lf-dock .lf-clear { width: 18px; flex: none; }
}
@container file-tools (max-width: 205px) {
  .lf-tools .lf-dock .lf-search { padding-inline: 6px; }
  .lf-tools .lf-dock .lf-search input::placeholder { color: transparent; }
  .lf-dock .lf-search:focus-within > svg, .lf-dock .lf-search:has(.lf-clear) > svg { display: none; }
}

.lf-tools .lf-filter-panel { max-height: min(76vh, 620px); overflow: auto; }
.lf-tools .lf-advanced { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.lf-tools .lf-advanced .lf-field { min-width: 0; }
.lf-tools .lf-advanced input[type="text"] { width: 100%; min-width: 0; }
.lf-item > .lf-check { width: 16px; height: 16px; flex: none; border-radius: 50%; border: 1px solid color-mix(in srgb, currentColor 24%, transparent); }
.lf-item.selected > .lf-check { background: var(--theme-main-text); border-color: transparent; display: grid; place-items: center; }
.lf-item.selected > .lf-check::after { content: ''; width: 5px; height: 5px; background: var(--theme-main-solid); border-radius: 50%; }
</style>
