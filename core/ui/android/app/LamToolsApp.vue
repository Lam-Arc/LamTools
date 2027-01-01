<template>
  <RemoteControlConsent v-if="appRuntime.platform === 'desktop' && appRuntime.capabilities.desktopWindow" />
  <div v-if="backendCrashed" class="core-status-banner" role="alert" data-backend-crashed-banner>
    <span class="core-status-banner-text"><SundayStatusMark kind="error" :size="18" /> {{ t("后端进程已停止响应（可能已崩溃）。请重启应用以恢复。") }}</span>
  </div>



  <OnboardingWizard
    v-if="showOnboarding || firstRunSetupVisible"
    :theme="theme"
    :first-run="firstRunSetupVisible"
    :model-ready="hasConfiguredProvider"
    :save-language="saveOnboardingLanguage"
    :save="onboardingCreateProvider"
    :load-preferences="loadOnboardingPreferences"
    :save-preferences="saveOnboardingPreferences"
    @skip="skipOnboarding"
    @finish="finishOnboarding"
  />
  <WorkspaceShell
    ref="shellRef"
    :inert="(showOnboarding || firstRunSetupVisible) || undefined"
    product-name="Sunday"
    sidebar-title="Sunday"
    :plugin-rpc="requestConfigOperation"
    :platform="appRuntime.platform"
    :compact-chrome="appRuntime.platform !== 'mobile'"
    :require-left-sidebar="Boolean(sidebarNavView)"
    :titlebar-left-sidebar="appRuntime.platform === 'desktop'"
    :class="{
      'workspace-shell--desktop-chat': appRuntime.platform === 'desktop' && !activePluginMode,
      'workspace-shell--mobile-chat-detail': mobileChatHeaderOpen,
      'workspace-shell--mobile-primary-assistant': mobileSundayOpen,
      'workspace-shell--split': splitEnabled && !workspace.state.hidden && desktopWorkspaceVisible,
      'workspace-shell--main-replaced': splitEnabled && !workspace.state.hidden && desktopWorkspaceVisible && Boolean(workspace.state.mainTab),
      'workspace-shell--browser-live': splitEnabled && !workspace.state.hidden && desktopWorkspaceVisible && (workspace.tabs.value.some(e => e.tab.kind === 'browser' && Boolean(e.tab.resource)) || workspace.floats.value.some(f => f.tab.kind === 'browser' && Boolean(f.tab.resource))),
    }"
    :style="[appRuntime.platform === 'mobile' ? {} : splitShellStyle, fullAreaMobileHeadStyle]"
    :storage-key="settingsStorageKey"
    :density="density"
    :theme="theme"
    :content-width="contentWidth"
    :show-sidebar-header="false"
    :show-sidebar-header-action="false"
    :show-sidebar-search-action="false"
    :show-sidebar-plugins-action="false"
    :show-sidebar-settings-action="appRuntime.platform === 'desktop'"
    :collapse-left-sidebar="appRuntime.platform === 'mobile' || Boolean(fullAreaView && !sidebarNavView) || desktopBrowserActive"
    :hide-main-header="Boolean(sidebarNavView)"
    :show-drawer-toggle="!fullAreaView && !splitEnabled && appRuntime.platform !== 'mobile'"
    :show-right-panel="false"
    hide-app-rail
    :main-content-full-bleed="activePluginMode?.pluginId === 'workflow'"
    :workflow-mode="activePluginMode?.pluginId === 'workflow'"
    :composer-has-value="Boolean(composerText.trim())"
    :composer-disabled="composerInputDisabled"
    :composer-send-disabled="composerSendDisabled"
    :composer-placeholder="composerPlaceholder"
    :composer-compact="composerCompact"
    :mobile-composer-options-open="mobileComposerOptionsOpen"
    :composer-action-mode="composerActionMode"
    :composer-hold-enabled="composerHoldEnabled"
    :composer-stop-title="composerStopTitle"
    :hide-composer="shouldHideComposer"
    :empty-session="isEmptySession"
    :composer-session-key="activeSessionId"
    :composer-session-ready="!historyLoading"
    @pointerdown.capture="activateSplitMain"
    @focusin.capture="activateSplitMain"
    @new-session="handleShellNewSession"
    @update:left-open="onLeftDrawerChange"
    @settings="openSettings"
    @plugins="openPlugins"
    @search="openSearch"
    @composer-submit="submitComposer"
    @composer-terminate="requestComposerTerminate"
    @composer-drop="handleComposerDrop"
  >
    <template v-if="appRuntime.platform === 'desktop'" #workspace-overlays>
      <RealtimeModeEntry ref="trayRealtimeEntry" :model-catalog="realtimeCatalog" :model-catalog-loading="modelsPending" :footer-target="realtimeFooterTarget"
        :footer-visible="Boolean(shellRef?.leftDrawerShown)" :request-rpc="appRuntime.requestRpc"
        :open-model-settings="() => openSettings('models')"
        :open-speech-settings="commandShellPlatform === 'windows' ? () => openSettings('speech') : undefined" />
    </template>
    <template v-if="appRuntime.platform !== 'mobile'" #window-controls="{ singleColumn, leftSidebar }">
      <WindowControls :show-in-preview="props.showPreviewTitleBar">
        <button
          v-if="leftSidebar"
          :ref="leftSidebar.setElement"
          type="button"
          class="btn btn--ghost project-sidebar-toggle window-left-sidebar-toggle"
          data-project-sidebar-toggle
          data-project-sidebar-placement="titlebar-right"
          :aria-controls="leftSidebar.controls"
          :aria-expanded="leftSidebar.expanded"
          :aria-label="leftSidebar.label"
          :title="leftSidebar.label"
          @click="leftSidebar.toggle"
        >
          <PanelLeft :size="16" :stroke-width="1.8" aria-hidden="true" />
        </button>
        <!-- user:“窄屏下这个东西去除”+(不在窄窗另设远程桌面文字键，复用设备连接入口)。 -->
        <CoreWorkspaceTabDrawer v-if="!singleColumn" :controller="workspace" />
      </WindowControls>
      <CoreUpdateCard
        v-if="updateCardOpen"
        :origin="updateRailOrigin"
        :current-version="updateCurrentVersion"
        :latest-version="updateLatestVersion"
        :notes="updateReleaseNotes"
        :state="updateCardState"
        :received="updateInstallReceived"
        :total="updateInstallTotal"
        :progress-label="updateInstallProgressLabel"
        :error="updateInstallError"
        @confirm="onUpdateConfirm"
        @cancel="onUpdateCardCancel"
        @closed="onUpdateCardClosed"
      />
    </template>
    <template v-if="appRuntime.platform !== 'mobile'" #root-utilities>
      <!-- user:“这个键挪到这个位置，同时，更新提示也在这个位置”+(外壳将同一组设备与更新操作放在会话栏页脚)。 -->
      <AppRail
        ref="appRailRef"
        utilities-only
        :active="fullAreaView === 'account' ? 'account' : undefined"
        :update-available="showUpdateShortcut"
        :update-action="updateRailAction"
        :update-busy="updateInstallState === 'downloading'"
        :update-label="updateRailLabel"
        @open="openAccount"
        @update="onRailUpdate"
      />
    </template>
    <template v-if="appRuntime.platform === 'desktop'" #sidebar-footer>
      <div ref="realtimeFooterTarget" class="core-realtime-footer-target" data-realtime-footer-target></div>
    </template>
    <template v-if="appRuntime.platform !== 'mobile' && !sidebarNavView && !fullAreaView" #root-entry>
      <CoreContentRoot :controller="workspace" :browser-entries="browserWorkspaceMenu" :select-layout="selectDesktopLayout" :icon-only="appRuntime.platform === 'desktop'" variant="axis" />
    </template>

    <template #primary>
      <div class="core-project-primary-actions">
        <div class="core-sidebar-mode-row" @pointerdown="startWindowDragFromBlank">
          <!-- user:“桌面端也有这个毛病，一起修”+(设置/插件/项目设置撤掉标题条时返回键跟着
               消失；这里在会话栏页名旁边补一个，动作与标题条里的那个完全一样)。 -->
          <button
            v-if="sidebarNavView"
            type="button"
            class="full-area-back"
            data-sidebar-nav-back
            :title="t('返回会话（Esc）')"
            :aria-label="t('返回会话')"
            @click="onFullAreaBack"
          >
            <ArrowLeft :size="15" :stroke-width="1.8" aria-hidden="true" />
          </button>
          <span
            v-if="sidebarNavView"
            class="core-sidebar-mode is-static"
            data-sidebar-nav-title
          >{{ sidebarNavTitle }}</span>
          <span v-else class="core-sidebar-mode-spacer" aria-hidden="true" />
          <button
            v-if="!sidebarNavView && appRuntime.platform !== 'mobile'"
            class="core-sidebar-search-entry"
            type="button"
            data-sidebar-search-entry
            :aria-label="t('搜索')"
            :title="t('搜索')"
            @click="openSearch"
          >
            <Search :size="15" :stroke-width="1.8" aria-hidden="true" />
          </button>
        </div>
        <div v-if="!sidebarNavView" class="core-project-primary-row">
          <button
            v-if="sidebarPrimaryActionLabel"
            class="sidebar-create-project"
            type="button"
            data-sidebar-primary-action
            :title="sidebarPrimaryActionLabel"
            :aria-label="sidebarPrimaryActionLabel"
            @click="invokeSidebarPrimaryAction"
          >
            <span aria-hidden="true">＋</span><span>{{ sidebarPrimaryActionLabel }}</span>
          </button>
          <!-- user:“新建项目右边的电脑和手机按钮是干什么的？点了为什么什么反应都没有，
               如果没有用，就把它去掉”+(它发的是一个没人接的事件，是个死按钮；设备切换
               现在在输入框上方的设备菜单里，这里不再留一个没有反应的图标)。 -->
        </div>
      </div>
    </template>

    <template #sidebar-body>
      <FullAreaSidebarNav
        v-if="sidebarNavView === 'settings'"
        :sections="coreSettingsSectionsForPlatform(commandShellPlatform)"
        :active-id="settingsSection"
        :aria-label="t('设置分区')"
        @select="settingsRef?.requestSection($event)"
      />
      <FullAreaSidebarNav
        v-else-if="sidebarNavView === 'plugins'"
        :sections="PLUGIN_SHELL_SECTIONS"
        :active-id="pluginsSection"
        :aria-label="t('插件分区')"
        @select="pluginsSection = $event"
      />
      <FullAreaSidebarNav
        v-else-if="sidebarNavView === 'project'"
        :sections="PROJECT_SETTINGS_SECTIONS"
        :active-id="projectSettingsSection"
        :aria-label="t('项目设置分区')"
        @select="projectSettingsRef?.requestSection($event)"
      />
      <component
        v-else-if="activePluginSurface?.sidebar?.component"
        :is="activePluginSurface.sidebar.component"
        v-bind="readPluginSurface(activePluginSurface.sidebar.componentProps, {})"
      />
      <SessionSidebar
        v-else
        :project-groups="sidebarGroups"
        :shared-order="activePluginMode ? undefined : sharedSidebarOrder"
        @order-change="saveSharedSidebarOrder"
        :protagonist="activePluginMode ? undefined : protagonistSession"
        :has-projects="sidebarHasProjects"
        :project-session-limit="8"
        pin-storage-key="lamtools-core.sidebar.pinned-projects"
        :active-session-id="sidebarActiveSessionId"
        :unread-completion-ids="unreadCompletionIds"
        :busy-project-ids="sidebarBusyProjectIds"
        :allow-project-new-session="sidebarAllowProjectNewSession"
        :allow-project-delete="sidebarAllowProjectDelete"
        :allow-project-click="sidebarAllowProjectClick"
        :allow-project-context-menu="sidebarAllowProjectContextMenu"
        :allow-session-delete="sidebarAllowSessionDelete"
        :allow-session-context-menu="sidebarAllowSessionContextMenu"
        :new-session-label="sidebarNewSessionLabel"
        :local-filter="appRuntime.platform === 'mobile'"
        @select-session="handleSidebarSession"
        @select-project="handleSidebarProject"
        @new-session="handleSidebarNewSession"
        @delete-project="deleteProject"
        @project-context-menu="openProjectActions"
        @rename-project="openProjectRename"
        @delete-session="deleteSession"
        @rename-session="renameSessionFromSidebar"
        @export-session="exportSession"
      >
        <!-- 桌面：全局搜索、资料库、定时任务、插件并作一排同规格图标。 -->
      </SessionSidebar>
    </template>

    <template #main-header>
      <!-- user:“顶部栏：左侧返回会话列表，中间会话名称，次级文字显示 Agent / 设备状态，
           右侧 `···` 更多菜单”+(手机 L2 顶部栏独立成条，消息区在它下面滚动；
           列表页与整版界面不渲染这一条)。 -->
      <MobileChatHeader
        v-if="mobileChatHeaderOpen"
        :title="activeSessionTitle"
        :page-title="mobilePageTitle"
        :tabs-count="mobilePageTabs.length"
        :project-name="isProtagonistSession(activeSessionId || '') ? t('个人助手') : currentProjectGroup?.name"
        :device-label="mobileDeviceLabel"
        :device-state="mobileDeviceState"
        @back="onMobileChatBack"
        @tabs="mobileTabsOpen = true"
        @more="openMobileChatMenu"
      >
        <template v-if="isProtagonistSession(activeSessionId || '') && !mobilePageTitle" #personal-status>
          <SundayPersonalStatusCard :request-rpc="appRuntime.requestRpc" :history-thread-id="activeSessionId || ''" :transport="transport" :project-id="activeProjectId" :work-root="activeProject?.workRoot" platform="mobile" @history="openSundayHistory(activeSessionId || '', $event)" :status="latestStatus" :remote-offline="remoteLinkDown" :awaiting-sub-agents="awaitingSubAgents" :typing="personalAssistantTyping" :tasks="delegatedTasks" :active-tasks="activeDelegatedTasks" :ledger-error="delegationError" :has-more="Boolean(delegationNext)" @refresh="refreshDelegations()" @more="moreDelegations()" @open="selectSession" />
        </template>
      </MobileChatHeader>
      <!-- 整版界面：顶部标题跟着切换，返回键就放在标题原来的位置。
           设置 / 插件例外：会话栏已经写着页名并列出分区，标题条整条撤掉，内容独占一页
           （整版界面这一层仍然成立，不会被下面的插件头部顶替）。 -->
      <template v-if="appRuntime.platform !== 'mobile' && fullAreaView">
        <div
          v-if="!sidebarNavView"
          class="thread-header full-area-header"
          data-full-area-header
          @pointerdown="startWindowDragFromBlank"
        >
          <button
            type="button"
            class="full-area-back"
            :title="t('返回会话（Esc）')"
            :aria-label="t('返回会话')"
            data-full-area-back
            @click="onFullAreaBack"
          >
            <ArrowLeft :size="15" :stroke-width="1.8" aria-hidden="true" />
          </button>
          <div class="full-area-heading">
            <h1 data-full-area-title>{{ fullAreaHeading.title }}</h1>
            <span>{{ fullAreaHeading.subtitle }}</span>
          </div>
          <div id="full-area-band-actions" class="full-area-band-actions"></div>
        </div>
      </template>
      <div v-else-if="appRuntime.platform !== 'mobile' && activePluginMode" class="workspace-plugin-header" data-plugin-header></div>
      <div v-else-if="appRuntime.platform !== 'mobile' && isProtagonistSession(activeSessionId || '')" class="core-personal-status-band">
        <SundayPersonalStatusCard :request-rpc="appRuntime.requestRpc" :history-thread-id="activeSessionId || ''" :transport="transport" :project-id="activeProjectId" :work-root="activeProject?.workRoot" platform="mobile" @history="openSundayHistory(activeSessionId || '', $event)" :status="latestStatus" :remote-offline="remoteLinkDown" :awaiting-sub-agents="awaitingSubAgents" :typing="personalAssistantTyping" :tasks="delegatedTasks" :active-tasks="activeDelegatedTasks" :ledger-error="delegationError" :has-more="Boolean(delegationNext)" @refresh="refreshDelegations()" @more="moreDelegations()" @open="selectSession" />
      </div>
      <div
        v-else-if="appRuntime.platform !== 'mobile' && activeSessionId"
        class="thread-header"
        data-session-header
        data-region="titlebar"
        @pointerdown="startWindowDragFromBlank"
      >
        <div class="core-project-heading">
          <span v-if="currentProjectGroup?.name && currentProjectGroup.name !== activeSessionTitle"
            class="core-project-context" :title="currentProjectGroup.name">{{ currentProjectGroup.name }}</span>
          <span v-if="currentProjectGroup?.name && currentProjectGroup.name !== activeSessionTitle" class="core-project-separator" aria-hidden="true">/</span>
          <CoreSessionTitleEditor :title="activeSessionTitle" :rename="renameActiveSession" />
        </div>
      </div>
    </template>

    <template #main-content>
      <!-- 手机没有顶部条：整版界面的返回键浮动在左上角，内容由 --full-area-head-inset 让位。 -->
      <button
        v-if="appRuntime.platform === 'mobile' && fullAreaView && !['arrange', 'library', 'settings'].includes(fullAreaView)"
        type="button"
        class="full-area-back full-area-mobile-back"
        :title="t('返回会话')"
        :aria-label="t('返回会话')"
        data-full-area-mobile-back
        @click="onFullAreaBack"
      >
        <ArrowLeft :size="16" :stroke-width="1.8" aria-hidden="true" />
      </button>
      <!-- user:“项目不应该和环境放在一个选项内”+(环境名单独一行；项目是列表里可折叠的父级，
           当前项目只做标记；长按项目标题进项目菜单，新建项目在列表底部)。 -->
      <MobileChatList
        v-if="mobileChatListOpen"
        :groups="mobileOrderedProjectGroups"
        preserve-order
        :startup-pending="!startupLoad.projects || !startupLoad.sessions"
        :startup-error="loadError || undefined"
        @retry-startup="retryMobileStartup"
        :active-session-id="sidebarActiveSessionId"
        :active-project-id="isProtagonistSession(activeSessionId || '') ? undefined : currentProjectGroup?.id"
        :environment-name="mobileDeviceLabel"
        :pinned-session-ids="pinnedSessionIds"
        :pin-key="mobileProjectCollapseKey"
        @open="openMobileSession"
        @create="createMobileSession"
        @create-session="createMobileSessionIn"
        @pick-environment="mobileContextOpen = true"
        @create-project="openMobileProjectCreate"
        @session-menu="openMobileSessionMenu"
        @project-menu="openMobileProjectMenu"
      >
      </MobileChatList>
      <!-- 整版界面：搜索 / 资料库 / 定时任务 互斥地占住聊天区域，返回或 Esc 退出。 -->
      <CoreSplitPluginPage v-if="fullAreaView === 'plugin' && mainPluginTab" :tab="mainPluginTab" :visible="true"
        :work-root="currentWorkRoot()" :request-rpc="requestConfigOperation" @open-page="openRelatedPluginPage" @open-file="openMainPluginFile" />
      <CoreAppPage v-else-if="fullAreaView" :page="fullAreaView" :bindings="primaryPageBindings" />
      <div
        v-if="activePluginMode"
        v-show="!pluginUsesCoreThread && !fullAreaView"
        class="plugin-mode-surface"
      >
        <PluginModeHost
          :plugin-id="activePluginMode.pluginId"
          :mode-id="activePluginMode.id"
        />
      </div>
      <CoreStartPage
        v-if="!fullAreaView && !activePluginMode && showCoreStartPage"
        v-show="!mobileChatListOpen"
        :has-project="projects.length > 0"
        :recent-projects="recentCoreProjects"
        @new-project="openProjectCreate()"
        @select-project="showProjectPicker = true"
        @new-session="createStartPageSession"
        @open-recent-project="openRecentProject"
      />
      <template v-else-if="!fullAreaView && (!activePluginMode || pluginUsesCoreThread)">
        <ChatOutlineNavigator
          v-if="!isEmptySession && !mobileChatListOpen"
          ref="outlineNavigator"
          :session-id="activeSessionId"
          :messages="messages"
          :request-rpc="appRuntime.requestRpc"
          :scroll-container="threadScrollEl"
          @select="locateMessage"
        />
        <!-- 分屏：主聊天区整体让出右侧一条，子代理卡贴在让出来的位置上。
             这里不拆任何容器——宽度由壳层变量推导，输入栏只是跟着变窄。 -->
        <section
          ref="threadScrollEl"
          class="thread"
          :inert="mobileChatListOpen || undefined"
          :data-source-session-id="activeSessionId || undefined"
          :class="{ 'thread--empty-session': isEmptySession, 'thread--behind-mobile-list': mobileChatListOpen }"
          @scroll.passive="handleThreadScroll"
          @wheel="handleThreadWheel"
        >
        <div class="thread-history-cap-slot">
          <Transition
            :css="false"
            @enter="enterHistoryCap"
            @leave="leaveHistoryCap"
            @enter-cancelled="cancelHistoryCapMotion"
            @leave-cancelled="cancelHistoryCapMotion"
          >
            <div
              v-if="historyPageNetworkLoading"
              ref="historyCapEl"
              class="thread-history-cap"
              role="status"
              aria-live="polite"
            >
              <SundayStatusMark kind="loading" :size="16" />
              <span>{{ t("正在加载更早消息") }}</span>
            </div>
          </Transition>
        </div>
        <HistoryLoadingIndicator :active="historyLoading" />
        <!-- user:“在胶囊和输入框中间放标志语”“胶囊放在输入框和说明中间”+(空会话从上
             到下：说明语 → 运行模式分段控件 → 输入框；发过第一条消息后整块消失)。 -->
        <!-- user:“有一个附件之后引导语和标题重叠”+(附件把输入框撑高，引导块没地方站了；
             一旦有附件就收起引导块，只留输入框，避免压住顶部标题)。 -->
        <div
          v-if="isEmptySession && !pendingAttachments.length"
          class="empty-session-hero"
          data-empty-session-hero
        >
          <h1 class="empty-session-slogan" :class="`is-${activeMode}`">
            {{ t(emptySessionSlogan) }}
          </h1>
          <CoreRunModeCapsule
            v-if="canChooseSessionMode(activeSessionId || '')"
            class="empty-session-mode"
            :model-value="activeMode"
            @update:model-value="executionControls.selectMode"
          />
        </div>
        <ChatThread
          v-else
          :messages="messages"
          :show-empty-state="!historyLoading"
          :assistant-model-labels="assistantModelLabels"
          :personal-assistant="isProtagonistSession(activeSessionId || '')"
          :delegations="delegatedTasks" :recent-outcomes="recentDelegationOutcomes"
          :history-started-at="snapshot?.sunday_history_started_at"
          @open-delegation="selectSession"
          :process-expanded-ids="processExpandedIds"

          :message-actions="true"
          :voice-scope="chatVoiceScope"
          :transport="transport"
          :project-id="activePluginMode ? undefined : (activeProjectId ?? selectedProjectId)"
          :work-root="activePluginMode ? undefined : activeProject?.workRoot"
          :active-turn-id="activeTurnId"
          :turn-active="activeTurnRunning"
          :turn-status="latestStatus"
          :locked-message-ids="lockedMessageIds"
          :read-edit-basis="readMessageEditBasis"
          :auto-plot-math="activeAppModeKey === 'study:study'"
          @toggle-process="toggleProcess"
          @decision-select="approvalController.handleDecision"
          @question-submit="handleQuestionSubmit"
          @question-skip="handleQuestionSkip"
          @fork-message="handleForkMessage"
          @rollback-message="handleRollbackMessage"
          @edit-message="handleEditMessage"
          @open-sub-agent="openSubAgentPane"
        >
          <template #tail>
            <CorePendingDecisionPanel
              v-if="isProtagonistSession(activeSessionId || '') && approvalDecisions.length"
              personal
              :items="approvalDecisions"
              :channel-ready="approvalChannelReady"
              @decision-select="handlePendingDecisionSelect"
            />
          </template>
        </ChatThread>
        <Transition name="thread-jump-latest">
          <button
            v-if="!isEmptySession && !threadScroll.autoFollow.value"
            type="button"
            class="thread-jump-latest optical-glass optical-glass--low-trans"
            :aria-label="t('回到最新消息')"
            :title="t('回到最新消息')"
            @click="threadScroll.scrollToBottom(true)"
          >
            <span
              v-if="activeTurnRunning"
              ref="latestActivityIndicator"
              class="thread-jump-latest-spinner"
              aria-hidden="true"
            >
              <LoaderCircle :size="16" :stroke-width="1.8" />
            </span>
            <ArrowDown v-else :size="16" :stroke-width="1.8" aria-hidden="true" />
          </button>
        </Transition>
        <div
          v-if="!isEmptySession"
          ref="threadBottomSentinel"
          class="thread-bottom-sentinel"
          aria-hidden="true"
        ></div>
        </section>
      </template>
    </template>

    <template #modals>
      <!-- user:“手机端内可以将分屏用全屏的方式展示，并在左上角保留返回键”+(同一套分屏，
           手机上整屏铺开，左上角一个返回键把分屏关掉，回到会话)。 -->
      <!-- user:“模型卡片也要改…同类问题”+(整版界面/设置打开时，手机的分屏槽仍然盖在上面：
           界面明明有内容，视觉上却是一片空白。整版视图期间把它一起隐掉)。 -->
      <!-- 手机不再借用分屏槽：它有自己的整页容器（single page = one screen）。 -->
      <div
        v-if="appRuntime.platform !== 'mobile'"
        v-show="desktopWorkspaceVisible"
        class="split-slot"
        :class="{ 'split-slot--open': splitEnabled }"
      >
        <!-- user:“注意出入口，进来页之后要能切、能返回”+(页面从会话栏下面开始，
             返回与标签抽屉都在那条栏上；页内不再压一枚浮动返回键抢内容)。 -->
        <!-- user:“同时开启 browser 时无法切到别的页面”+(保持 CoreWorkspace 常驻并用 v-show 控制显隐，避免切回 Browser 时丢失几何尺寸测量而白屏；整版页面时置 visible=false 让原生网页同步让出层级) -->
        <CoreWorkspace v-show="splitEnabled && desktopWorkspaceVisible" :controller="workspace" :work-root="splitWorkRoot" :dirty="splitDirtyTabs" @geometry="splitShellStyle = $event">
        <template #default="{ tab, pane, visible }">
          <CoreSplitContent v-if="tab && !(pane === 'main' && tab.kind === 'agent')" :key="tab.id" :tab="tab" :pane="pane" :visible="visible && splitEnabled && desktopWorkspaceVisible" :controller="workspace" :documents="splitDocuments" :bindings="pageBindings" :browser-tools="browserToolModules" :browser-home-shortcuts="browserHomeShortcuts" :work-root="splitWorkRoot" :transport="transport" :messages="messages" :active-session-id="activeSessionId || ''" :member-statuses="sessionActivity.memberStatuses" :member-status-records="sessionActivity.memberStatusRecords" :durable-records="effectiveSubAgentRecords" :member-wait-known="sessionActivity.memberWaitKnown" :running-member-names="sessionActivity.runningMemberNames" :main-running="activeTurnRunning" @dirty="setSplitDirty" @decision-select="handlePendingDecisionSelect" @open-sub-agent="openSubAgentPane" />
        </template>
        </CoreWorkspace>
      </div>
      <!-- user:“桌面的分屏标签页对于手机来说，等于换页”+(手机上的页就是整块屏幕：
           会话栏留着当出口，页内容从上到下铺满；不再借用桌面的分屏几何)。 -->
      <div
        v-if="appRuntime.platform === 'mobile' && mobilePageKept"
        v-show="Boolean(mobilePageTab)"
        class="mobile-page"
        data-mobile-page
      >
        <!-- user:“桌面的分屏标签页对于手机来说，等于换页”+(网页页自己带一条地址栏，
             下面那块区域由宿主把原生网页按同一矩形摆上去；桌面那套分屏组件不参与手机)。 -->
        <div v-if="mobilePageKept.tab.kind === 'browser'" class="mobile-page-web" data-mobile-page-web>
          <div class="mobile-page-web__bar">
            <span class="mobile-page-web__url" :class="{ 'is-error': mobilePageError }">{{ mobilePageError || mobilePageKept.tab.resource }}</span>
            <button
              type="button"
              class="mobile-page-web__action"
              :aria-label="t('刷新')"
              data-mobile-page-reload
              @click="reloadMobilePage"
            >{{ t("刷新") }}</button>
          </div>
          <div class="mobile-page-web__surface" data-mobile-page-surface></div>
        </div>
        <CoreSplitContent
          v-else
          :key="mobilePageKept.tab.id"
          :tab="mobilePageKept.tab"
          :pane="mobilePageKept.pane"
          :visible="Boolean(mobilePageTab)"
          :controller="workspace"
          :documents="splitDocuments"
          :bindings="pageBindings"
          :work-root="splitWorkRoot"
          :transport="transport"
          :messages="messages"
          :active-session-id="activeSessionId || ''"
          :member-statuses="sessionActivity.memberStatuses"
          :member-status-records="sessionActivity.memberStatusRecords"
          :durable-records="effectiveSubAgentRecords"
          :member-wait-known="sessionActivity.memberWaitKnown"
          :running-member-names="sessionActivity.runningMemberNames"
          :main-running="activeTurnRunning"
          @dirty="setSplitDirty"
          @decision-select="handlePendingDecisionSelect"
          @open-sub-agent="openSubAgentPane"
        />
      </div>
      <!-- user:“桌面的分屏标签页对于手机来说，等于换页”+(抽屉是页面的总入口：切页、回会话、关页都在这里)。 -->
      <MobileTabsDrawer
        v-if="appRuntime.platform === 'mobile'"
        :open="mobileTabsOpen"
        :active-id="mobilePageId"
        :session-title="activeSessionTitle"
        :tabs="mobilePageTabs"
        @close="mobileTabsOpen = false"
        @select="openMobilePage"
        @close-tab="closeMobilePage"
      />
      <div v-if="activePluginMode" class="workspace-plugin-modal" data-plugin-modal></div>
      <!-- user:“手机抽屉里的会话侧栏”+(手机不再有会话抽屉，但新建/选择项目仍是手机要用的动作：
           两个弹窗本来就 Teleport 到 body，这里挪到无条件渲染的插槽，两个平台都能弹出)。 -->
      <CoreProjectCreate
        v-if="showProjectCreate && !activePluginMode"
        :loading="projectCreateLoading"
        :error="projectCreateError"
        :transport="transport"
        :local-only="appRuntime.capabilities.localProjects?.value === true"
        compact
        @submit="createProject"
        @cancel="closeProjectCreate"
      />
      <CoreProjectPicker
        v-if="showProjectPicker && !activePluginMode"
        :projects="ordinaryProjects"
        @select="selectRegisteredProject"
        @cancel="showProjectPicker = false"
      />
    </template>

    <template #runtime-overlay>
      <RuntimeChecklistCard v-if="!activePluginMode" :step-groups="stepGroups" />
    </template>

    <template #composer-preamble>
      <PluginSystemContributions :request-rpc="requestConfigOperation" region="composer" />
    </template>

    <template #composer-attachments>
      <!-- user:“还有输入框内，也需要显示”+(待发附件在输入框内以媒体卡片/文档胶囊展示，
           文本里的 @ 位置只保留类型图标)。 -->
      <AttachmentTray
        v-if="pendingAttachments.length"
        :attachments="pendingAttachments"
        :transport="transport"
        @preview="previewComposerAttachment"
        @open="openPendingAttachment"
        @remove="removeComposerAttachment"
        @retry="retryComposerAttachment"
      />
    </template>

    <template #composer-queue-panel>
      <!-- user:“你悬浮的胶囊应该在它的上方，它不存在时在输入栏的上方”+(发送状态胶囊
           与目标/排队托盘共用输入栏上沿的同一挂载点，胶囊排在最上面)。 -->
      <CoreSubmissionStatus
        :submissions="visibleSubmissions"
        :can-edit="!composerText.trim() && pendingAttachments.length === 0"
        :busy="liveComposerController.submitting.value"
        @retry="liveComposerController.retrySubmission"
        @edit="liveComposerController.editSubmission"
        @dismiss="liveComposerController.dismissSubmission"
      />
      <CoreQueuedInputTray
        :goal="activeGoal || undefined"
        v-model:draft="queuedInputDraft"
        :items="queuedInputs"
        :editing-id="editingQueuedInputId"
        :can-guide="canGuideQueuedInput"
        :submitting-ids="queueController.submittingItemIds.value"
        :error="queueController.lastError.value"
        @edit="(item) => handleQueuedInputEdit(item as CoreQueuedInput)"
        @save="(item) => queueController.save(item as CoreQueuedInput)"
        @cancel="queueController.cancelEdit"
        @delete="(item) => queueController.remove(item as CoreQueuedInput)"
        @guide="(item) => queueController.guide(item as CoreQueuedInput)"
        @reorder="(items) => queueController.reorder(items as CoreQueuedInput[])"
        @cancel-goal="handleCancelGoal"
      />
    </template>

    <template #composer-popover>
      <CommandPalette
        v-if="commandPaletteVisible"
        :commands="commandPalette.filteredCommands.value"
        :active-index="commandPalette.activeIndex.value"
        @select="liveComposerController.selectCommand"
      />
    </template>

    <template #composer-status>
      <div v-if="dictationAvailable" ref="dictationPanel" />
    </template>

    <template #composer-textarea>
      <CorePendingDecisionPanel
        v-if="composerTakenOver"
        compact
        :items="approvalDecisions"
        :channel-ready="approvalChannelReady"
        @decision-select="handlePendingDecisionSelect"
      />
      <template v-else>
        <InlineFileComposer
          ref="composerTextareaEl"
          v-model="composerText"
          :attachments="pendingAttachments"
          :suggestions="composerReferenceSuggestions"
          :disabled="composerInputDisabled"
          :placeholder="dictating ? t('正在听写') : composerPlaceholder"
          :dictation-preview="dictationPreview"
          @input="handleComposerInput"
          @click="updateComposerCursor"
          @keyup="handleComposerKeyup"
          @keydown="handleComposerKeydown"
          @paste="handleComposerPaste"
          @contextmenu="openComposerContextMenu"
          @request-suggestions="loadComposerReferenceSuggestions"
          @reference-file="registerComposerReference"
          @retry-file="retryComposerReference"
          @preview-file="previewComposerPath"
          @reveal-file="revealComposerPath"
        />
        <ReferenceItems ref="composerPreview" preview-only :attachments="pendingAttachments" :transport="transport" :project-id="activeProjectId" :work-root="activeProject?.workRoot" />
      </template>
    </template>

    <template #composer-before-action>
      <ComposerDictation
        v-if="dictationAvailable"
        :panel="dictationPanel"
        :session="chatVoiceScope"
        @active="dictating = $event"
        @live-transcript="dictationPreview = $event"
        @commit="insertDictation"
      />
    </template>

    <template v-if="appRuntime.platform === 'mobile'" #composer-attach-button>
      <AttachmentSourceMenu
        categorized
        :disabled="!appRuntime.capabilities.files"
        @pointerdown.capture="rememberAttachmentSelection"
        @select="chooseAttachments"
      />
    </template>

    <template #composer-tools>
      <CoreExecutionControls
        :model-value="selectedModelId"
        :thinking-mode="selectedThinkingMode"
        :shallow-thinking-enabled="shallowThinkingEnabled"
        :active-mode="activeMode"
        hide-mode
        :runtime-mode-label="runtimeModeLabel"
        :permission-preset="permissionPreset"
        :model-options="modelOptions"
        :model-loading="modelsPending"
        allow-model-create
        @add-model="openComposerModelCreate"
        :catalog-view="modelCatalogView"
        :thinking-mode-options="thinkingModeOptions"
        shallow-label="Shallow"
        @update:model-value="executionControls.selectModel"
        @update:catalog-view="updateModelCatalogView"
        @update:thinking-mode="executionControls.selectThinkingMode"
        @update:shallow-thinking-enabled="setShallowThinking"

        @update:permission-preset="executionControls.selectPermissionPreset"
      >
        <template v-if="appRuntime.platform !== 'mobile'" #leading>
          <AttachmentSourceMenu
            :categorized="false"
            :disabled="!appRuntime.capabilities.files"
            @pointerdown.capture="rememberAttachmentSelection"
            @select="chooseAttachments"
          />
        </template>
        <template #runtime-indicator>
          <CoreSubAgentActivityIndicator
            :active="awaitingSubAgents"
            :names="pendingSubAgentNames"
          />
        </template>
        <!-- user:“工作环境的切换从输入框挪到设备连接那个页面”+(所以这里不再有第二个入口)。 -->
      </CoreExecutionControls>
    </template>


  </WorkspaceShell>

  <!-- user:“一级入口收敛为四项，底部常驻”+(手机底部导航：对话 / 工作区 / 任务 / 设置；
       插件与远程连接收进设置，抽屉页脚不再重复摆一份)。 -->
  <!-- Personal assistant is a root destination; project conversation details hide the root navigation. -->
  <MobileBottomNav
    v-if="appRuntime.platform === 'mobile' && (!mobileChatHeaderOpen || mobileSundayOpen)"
    :active="mobileNavActive"
    :sunday-available="Boolean(protagonistSession)"
    :sessions="coreSessions"
    @select="onMobileNavSelect"
  />

  <!-- user:“点击后打开环境与项目选择面板”+(先环境、再项目；选中项目即切换会话列表)。 -->
  <!-- user:“项目不应该和环境放在一个选项内”+(这张面板只说运行环境；项目与会话在列表里按项目折叠，
       新建项目也在列表底部，不再塞进这张面板)。 -->
  <!-- user:“以及连接的入口在哪里？点击选择环境应该提供入口，这样才够直觉”+
       (面板里除了当前环境，直接给一条「连接电脑」：扫码或粘贴票据，落到 设置 → 设备连接)。 -->
  <MobileContextPicker
    v-if="appRuntime.platform === 'mobile'"
    :open="mobileContextOpen"
    :environment-name="mobileDeviceLabel"
    :remote-connected="mobileDeviceState === 'remote'"
    :active-id="appRuntime.capabilities.remote?.peer || 'local'"
    @close="mobileContextOpen = false"
    @connect="openMobileConnect"
  />

  <!-- user:“顶部 `··· → 会话信息`”+(L3 会话信息页：基础信息、置顶、导出、删除；
       挂在应用层，切会话或删除后自动关闭)。 -->
  <MobileSessionSettings
    v-if="appRuntime.platform === 'mobile'"
    :open="mobileSessionSettingsOpen && !isProtagonistSession(activeSessionId || '')"
    :title="activeSessionTitle"
    :project-name="isProtagonistSession(activeSessionId || '') ? t('个人助手') : currentProjectGroup?.name"
    :device-label="mobileDeviceLabel"
    :device-state="mobileDeviceState"
    :created-at="mobileSessionRecord?.createdAt"
    :pinned="mobileSessionPinned"
    @close="mobileSessionSettingsOpen = false"
    @rename="openMobileRename(activeSessionId || '')"
    @toggle-pin="toggleMobileSessionPin(activeSessionId || '')"
    @export="exportMobileActiveSession"
    @delete="deleteMobileSession(activeSessionId || '')"
  />

  <!-- user:“长按置顶、重命名、归档、删除等操作”+(重命名复用确认弹窗的输入形态：
       有输入、忙碌状态，键盘回车即保存)。 -->
  <CoreConfirmDialog
    :open="appRuntime.platform === 'mobile' && Boolean(mobileRenameSessionId)"
    :title="t('重命名会话')"
    input
    :input-value="mobileRenameDraft"
    :input-placeholder="t('会话名称')"
    :loading="mobileRenameBusy"
    :confirm-label="t('保存')"
    data-mobile-session-rename-dialog
    @update:input-value="mobileRenameDraft = $event"
    @confirm="submitMobileRename"
    @cancel="mobileRenameSessionId = null"
  />

  <!-- user:“我不是说这个胶囊放在屏幕的最上方，紧贴屏幕上面吗”+(状态胶囊搬进覆盖层窗口，这里不留副本。) -->

  <ContextMenuHost />
  <!-- user：“灯箱：浮层盖在会话上，看完即关，不打断对话”+
       (预览器宕位挂在应用层：任何界面里点了媒体文件都能盖上来，切界面也不丢。) -->
  <PreviewLightbox :transport="transport" />
  <SundayHistoryPanel :mode="sundayHistoryMode" :thread-id="sundayHistoryThread"
    :request-rpc="appRuntime.requestRpc" :transport="transport"
    :project-id="activeProjectId" :work-root="activeProject?.workRoot"
    @close="sundayHistoryMode = null" @reset="refreshPersonalHistory" />

  <!-- user:“我只要切换界面，编辑就自动取消了，那它不是永远不可能编辑到主界面吗”+
       (编辑器挂在应用层：从设置页点开后切到任何界面都不卸载，贴着当前界面继续编辑。) -->
  <ThemeStudio v-if="themeStudioOpen" />
  <CoreConfirmDialog
    :open="Boolean(appConfirm)"
    :title="appConfirm?.title || ''"
    :detail="appConfirm?.detail || ''"
    :confirm-label="appConfirm?.confirmLabel"
    @cancel="appConfirm = null"
    @confirm="confirmAppAction"
  />
  <!-- 从方案发起任务前先问清楚：这份方案在哪个项目里开工 / 讨论 / 审查。 -->
  <CoreProjectPicker
    v-if="pendingPlanLaunch"
    :projects="ordinaryProjects"
    @select="confirmPlanLaunchProject"
    @cancel="pendingPlanLaunch = null"
  />
  <SelectionAssistant
    :session-id="activeSessionId"
    :mode="activeAppModeKey"
    :theme-mode="effectiveThemeMode"
    :jump="jumpToStudyMark"
  />

  <!-- 全窗口拖拽上传遮罩：拖入文件时亮起，松开即上传到当前会话 -->
  <div
    v-if="dragActive"
    class="attachment-drop-overlay"
    @dragover.prevent
    @drop.prevent="handleAttachmentDrop"
  >
    <div class="attachment-drop-card">
      <Upload class="attachment-drop-icon" :size="28" aria-hidden="true" />
      <p class="attachment-drop-title">{{ t("松开鼠标上传附件") }}</p>
      <p class="attachment-drop-hint">{{ t("添加到当前会话") }}</p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { projectGroupsInSharedOrder, useSidebarOrderSync, type SidebarOrder } from '@/composables/useSidebarOrderSync.ts'
import { loadedCompletion, useCompletionReminders } from '@/composables/useCompletionReminders'
import SundayStatusMark from '@/components/SundayStatusMark.vue'
import RemoteControlConsent from '@/components/RemoteControlConsent.vue'
import { encodeMultipartFile, RemoteUploadFileTooLargeError } from '@/composer/upload'
import { isLocalPickedPath, localPickedFile, postFileMultipart, postLocalFile, postLocalFileRef } from '@/file-library/android-picker'
import ReferenceItems from '@/components/ReferenceItems.vue'
import AttachmentTray from '@/components/AttachmentTray.vue'
import InlineFileComposer, { type ComposerEditorHandle } from '@/components/InlineFileComposer.vue'
import { fileReference, insertReferences, replaceReference, referenceSpans, type ReferenceSelection } from '@/composer/fileReferences'
import { clearComposerDraft, readComposerDraft, writeComposerDraft, resolveComposerDraftStorage } from '@/composer/drafts'

import { t } from '@/i18n/index.ts'
// user:“让 Agent Loop 能直接调用”+(浏览器 Agent 通道的宿主侧执行器只在这个窗口里跑，
// 网页本身永远拿不到 Tauri IPC)。
import { startBrowserAgentBridge } from '@/browser/agentBridge'

import { loadUiLanguage, saveUiLanguage, type UiLanguage } from '@/i18n/index.ts'
import { usePreferenceSync } from '@/composables/usePreferenceSync.ts'
// user:“网页收不起来”+(收起/关页由宿主按自己的 key 记账执行，界面这里只发命令)。
import { invoke, isTauri } from '@tauri-apps/api/core'
import { deviceFileTransfer } from '@/file-library/device-transfer'
import {
  computed,
  provide,
  defineAsyncComponent,
  nextTick,
  onBeforeUnmount,
  onMounted,
  onUnmounted,
  ref,
  watch,
} from 'vue'
import { gsap } from 'gsap'
import {
  ArrowDown,
  ArrowLeft,
  CalendarClock,
  ClipboardPaste,
  Copy,
  FolderOpen,
  Globe,
  LoaderCircle,
  LibraryBig,
  Monitor,
  MonitorSmartphone,
  MonitorPlay,
  PanelLeft,
  Plus,
  Scissors,
  Search,
  Settings,
  TextSelect,
  Upload
} from 'lucide-vue-next'
import type {
  CoreAttachment,
  CoreMessageEditRequest,
  CoreSessionListItem,
  CoreSubAgentDurableRecord,
  CoreSubAgentRun,
} from '@/types.ts'
import { isInternalSession, isPluginOwnedSession } from '@/sessions/visibility.ts'
import { useSessionCompletionNotices } from '@/composables/useSessionCompletionNotices.ts'
// user:“不再留拖拽的空位，而是非交互区域均可拖拽”+(标题带的空白处直接拖窗)。
import { startWindowDragFromBlank } from '@/composables/useWindowDrag.ts'
import { createModeSessionState } from '@/sessions/mode-state.ts'
import {
  buildCoreProjectGroups,
  isProjectRevision,
  type CoreProject,
  type CoreProjectColorKey,
  type CoreProjectCreatePayload,
  type CoreProjectIconKey,
} from '@/projects/types.ts'
import { CoreProjectHttpError, createCoreProjectClient } from '@/projects/client.ts'
import { createCoreProjectWorkspaceActions } from '@/projects/workspace.ts'
import {
  lockedMessageIdsBeforeCompaction,
  snapshotRevision,
  selectVisiblePendingDecisions,
  type CoreQueuedInput,
} from '@/appServer/index.ts'
import type { LamToolsTransport, TransportHttpResponse } from '@/transport/index.ts'
import { NOTICE_AFTER_MS, shouldNotify } from '@/app/remoteReconnect.ts'
import { isRetryableRpcError } from '@/app/rpcRetry.ts'
import type { LamToolsRuntime, RuntimeFileSource } from '@/app/runtime.ts'
import { buildCoreComposerHighlightSegments } from '@/composer/inputItems.ts'
import { resolveChecklistGroups } from '@/runtime/checklist.ts'
import {
  coreApplyHistoryScrollCeiling,
  coreHistoryAutoLoadThreshold,
  coreShouldAutoLoadHistory,
  createIdleHistoryMount,
  readUpdateAutoCheck,
  useCoreAutoFollowScroll,
  useCoreExecutionControlsState,
  useCoreGoals,
  usePendingAttachments,
  useCoreUiPreferences,
  coreUpdateStateKey,
  useCoreUpdateState,
  createCoreConnectionErrorToastGate,
  showToast,
  type CoreComposerControls,
} from '@/composables/index.ts'
// user:“接管时把 Cookie 和 User-Agent 传给 aria2”+(浏览器下载由宿主统一投递给 EasyNet)。
import { useBrowserDownloadHandoff } from '@/app/useBrowserDownloadHandoff'
import { browserNetworkState } from '@/split/native'

// user:“合并去重”+(附件托盘已并入输入栏，应用侧只保留待发附件状态)
import AttachmentSourceMenu from '@/components/AttachmentSourceMenu.vue'
import CoreSubmissionStatus from '@/components/CoreSubmissionStatus.vue'
import ChatThread from '@/components/ChatThread.vue'
import { THEME_STUDIO_STORAGE_KEY } from '@/themeStudio/constants.ts'
import { applyStoredPublishedTheme } from '@/themeStudio/bootstrap.ts'
import ChatOutlineNavigator from '@/components/ChatOutlineNavigator.vue'
import MobileBottomNav, { type MobileNavKey } from '@/components/MobileBottomNav.vue'
import MobileChatList from '@/components/MobileChatList.vue'
import { runtimeDeviceName } from '@/app/remoteSession.ts'
import MobileContextPicker from '@/components/MobileContextPicker.vue'
import { topSundayDialog } from '@/composables/sundayDialogStack'
import SundayPersonalStatusCard from "@/components/SundayPersonalStatusCard.vue"
import { useSundayDelegations } from "@/composables/useSundayDelegations"
import MobileChatHeader from '@/components/MobileChatHeader.vue'
import MobileTabsDrawer from '@/components/MobileTabsDrawer.vue'

/** user:“桌面的分屏标签页对于手机来说，等于换页”+(抽屉里的一行 = 一页)。 */
interface MobileTabItem {
  id: string
  title: string
  kind: string
}
import MobileSessionSettings from '@/components/MobileSessionSettings.vue'
import CommandPalette from '@/components/CommandPalette.vue'
import { useComputerUseOverlay } from '@/computerUse/useComputerUseOverlay'
import AppRail from '@/components/AppRail.vue'
import { credentialsConfigured } from '@/components/model-catalog/access'
import { firstRunVisibleAfterStartup, isFirstRunClosed, readFirstRunMemory, writeFirstRunMemory } from '@/firstRun/firstRun.ts'
import { loadAgentPreferences, saveAgentPreferences, type FirstRunAgentPreferences } from '@/firstRun/agentPreferences.ts'
import CoreUpdateCard from '@/components/CoreUpdateCard.vue'
import CoreExecutionControls from '@/components/CoreExecutionControls.vue'
import ComposerDictation from '@/components/ComposerDictation.vue'
import CoreRunModeCapsule from '@/components/CoreRunModeCapsule.vue'
import CoreQueuedInputTray from '@/components/CoreQueuedInputTray.vue'
import CoreConfirmDialog from '@/components/CoreConfirmDialog.vue'
import SundayHistoryPanel from '@/components/SundayHistoryPanel.vue'
import CorePendingDecisionPanel from '@/components/CorePendingDecisionPanel.vue'
import HistoryLoadingIndicator from '@/components/HistoryLoadingIndicator.vue'
import CoreProjectCreate from '@/components/CoreProjectCreate.vue'
import CoreProjectPicker from '@/components/CoreProjectPicker.vue'
import CoreStartPage, { type CoreRecentProject } from '@/components/CoreStartPage.vue'
import CoreSessionTitleEditor from '@/components/CoreSessionTitleEditor.vue'
import { ContextMenuHost } from '@/components/context-menu/index.ts'
import PreviewLightbox from '@/preview/PreviewLightbox.vue'
import { PREVIEW_COMPOSER_KEY } from '@/preview/composerBridge'
import { useThemeStudio } from '@/composables/useThemeStudio.ts'
// 界面编辑器按需加载：打开才拉取编辑器代码，日常运行不为此付出体积（设计 §16 性能验收）。
const ThemeStudio = defineAsyncComponent(() => import('@/components/ThemeStudio.vue'))
const { studioOpen: themeStudioOpen } = useThemeStudio()
import SelectionAssistant from '@/study/SelectionAssistant.vue'
import type { MarkAnchor } from '@/study/types.ts'
import { selectionEvents } from '@/study/annotations.ts'
import { openContextMenu } from '@/components/context-menu/context-menu.ts'
import type { ContextMenuEntry } from '@/components/context-menu/types.ts'
import type { BrowserHomeShortcuts } from '@/split/browserHome'
import { EASYNET_DIRECT_PAGES, EASYNET_PAGE, isEasyNetPage, legacyEasyNetTarget } from '@/split/easyNetPage'
import PluginIcon from '@/icons/PluginIcon.vue'
import OnboardingWizard from '@/components/OnboardingWizard.vue'
import FullAreaSidebarNav from '@/components/FullAreaSidebarNav.vue'
import { pointToLocalModelDownload, localModelDownloadFocus } from '@/transfer/downloadHandoff'
import { coreSettingsSectionsForPlatform, PLUGIN_SHELL_SECTIONS, PROJECT_SETTINGS_SECTIONS } from '@/components/settingsSections.ts'
import { createOverlayDraftHandoff, installOverlayAction } from '@/core-app/overlayAction.ts'
import SearchShell, { type SearchCommand, type StudySearchHit } from '@/components/SearchShell.vue'
import { type PlanAction, type PlanLaunchSource } from '@/components/PlanLibraryView.vue'
import { buildPlanLaunchPrompt, type PlanLaunchAction } from '@/app/planLaunch.ts'
import { noteAgentDraft, openAgentNotePreview, type NoteAgentLaunch } from '@/app/noteAgentLaunch'
import type {
  CoreSettingsModelPayload,
  CoreSettingsProviderPayload,
} from '@/components/CoreSettings.vue'
import SundayLogo from '@/components/SundayLogo.vue'
import RuntimeChecklistCard from '@/components/RuntimeChecklistCard.vue'
import { canChooseSessionMode, isProtagonistSession, isProtagonistProject } from "@/projects/sessionArchitecture"
import SessionSidebar, { type SessionExportFormat } from '@/components/SessionSidebar.vue'
import WorkspaceShell from '@/components/WorkspaceShell.vue'
import { useWorkspaceToolModules } from '@/right-sidebar/useWorkspaceToolModules'
import CoreAppPage from '@/components/CoreAppPage.vue'
import { useCorePageBindings } from '@/app/useCorePageBindings'
import CoreWorkspace from '@/components/CoreWorkspace.vue'
import CoreWorkspaceTabDrawer from '@/components/CoreWorkspaceTabDrawer.vue'
import CoreContentRoot from '@/components/CoreContentRoot.vue'
import CoreSplitContent from '@/components/CoreSplitContent.vue'
import { useWorkspace } from '@/workspace/useWorkspace'
import type { WorkspaceLayout } from '@/workspace'
import { openFileInSplit, openFileWithDefaultApp } from '@/split/openFile'
// user:“入口藏得深…会话里的链接可直接打开内置浏览器”+(四处入口共用同一套判定与同一个 opener)。
import { openLinkInCurrentPage, registerBrowserEntry } from '@/browser/entry'
import { bindBrowserTab, browserNative, forgetBrowserTab, splitTabForNative } from '@/split/native'
import { listen } from '@tauri-apps/api/event'
import { createAuxiliaryWorkspace, AuxiliaryWorkspaceKey } from '@/auxiliary/workspace'
import { createSplitDocuments } from '@/split/documents'
import { Columns2, PictureInPicture2  } from 'lucide-vue-next'
import CoreSubAgentActivityIndicator from '@/components/CoreSubAgentActivityIndicator.vue'
import { selectCoreSubAgentRun, type CoreSubAgentRef } from '@/agents/subAgentProjection.ts'
import { pickSubAgentPane, subAgentTabMatches } from '@/agents/subAgentTabs'
import { subAgentRunIdentity } from '@/agents/subAgentDisplay.ts'
import WindowControls from '@/components/TitleBar.vue'
import RealtimeModeEntry from '@/components/RealtimeModeEntry.vue'
import { loadReadingPreferences } from '@/speech/replyPlayback'
import { useTrayMainSource } from '@/tray/mainSource'
import PluginModeHost from '@/components/PluginModeHost.vue'
import PluginSystemContributions from '@/components/PluginSystemContributions.vue'
import { refreshPluginUIModes } from '@/plugins/api.ts'
import { contributionState, ensureContributions, setContributionsRpc } from '@/plugins/contributions.ts'
import { findPluginFilePage, pluginPageKey, type PluginPageEntry } from '@/plugins/pages'
import CoreSplitPluginPage from '@/components/CoreSplitPluginPage.vue'
import type { SplitTab } from '@/workspace/types'
// user:“悬浮窗的全局入口”“补一个全局切换（Ctrl+Shift+M 循环三态）”+
// (宿主也是入口之一：竖栏、命令面板、快捷键都读 surfaceModes 的同一份可用性与互斥结论，不自己另算一套)。
import { listModes } from '@/plugins/registry.ts'
import {
  provideCorePluginModeContext,
  readPluginSurface,
  createPluginModeRuntime,
} from '@/plugins/context.ts'
import type { PluginModeSurface } from '@/plugins/context.ts'
import type { PluginMode } from '@/plugins/types.ts'
import type { CoreModelCatalogView, CorePermissionPreset } from '@/composer/execution.ts'
import { coreModelSelectOptions } from '@/composer/execution.ts'
import { migrateSessionRunModeMetadata, readSessionComposerControls, sessionComposerParams } from '@/composer/sessionComposer.ts'
import { copyText } from '@/helpers/clipboard.ts'
import { absoluteArtifactPath } from '@/artifacts/model.ts'


type RawSession = {
  completion_id?: string
  id: string
  title: string
  project_id?: string
  groupId?: string
  status?: string
  created_at?: string
  createdAt?: string
  updated_at?: string
  updatedAt?: string
  metadata?: Record<string, unknown>
}

type SessionExportExtension = 'md' | 'txt' | 'jsonl' | 'json' | 'zip'

type RawModel = {
  id: string
  catalog_provider_id?: string
  catalog_alias_of?: string
  provider_id?: string
  model_id?: string
  display_name?: string
  context_window?: number
  max_output_tokens?: number
  thinking_supported?: boolean
  thinking_budget?: number
  reasoning_off_supported?: boolean
  temperature?: number
  capability?: string
  notes?: string
  is_default?: boolean
  enabled?: boolean
  pricing?: Record<string, number | string>
  extra?: Record<string, unknown> | null
}

type RawProvider = {
  id: string
  catalog_provider_id?: string
  name: string
  api_type?: string
  base_url?: string
  has_api_key?: boolean
  key_optional?: boolean
  extra?: Record<string, unknown> | null
}

type RawModelGroup = {
  id: string
  name: string
  model_ids: string[]
  revision?: number
  is_system?: boolean
}

const props = defineProps<{
  runtime: LamToolsRuntime
  showPreviewTitleBar?: boolean
  mobileDialogOpen?: boolean
}>()
const emit = defineEmits<{
  'left-drawer-change': [value: boolean]
  'mobile-mode-state': [payload: {
    label: string
    title: string
    canToggle: boolean
    activeId: string
    options: Array<{ id: string; label: string }>
  }]
  'sync-request': []
}>()

// user:“点远程连接后看起来没反应”+(手机上的图标排开的是整版界面，打开后先把抽屉收起)。
function onLeftDrawerChange(value: boolean): void {
  if (value && appRuntime.platform !== 'mobile') void sidebarOrderSync.refresh()
  emit('left-drawer-change', value)
}
const appRuntime = props.runtime
// Load the shared preference for desktop, mobile and the real-UI showcase.
// user:“类似的时序问题不要再犯，检查”+(语言偏好也只读一次就定终身：通道没就绪那一次
// 失败，界面语言就再也回不来。重试几次，仍然失败才保持现有的简体中文默认)。
void withRetry(() => loadUiLanguage(appRuntime.requestRpc), 3).catch(() => undefined)
const commandShellPlatform = (() => {
  if (appRuntime.platform === 'mobile') return 'mobile' as const
  if (appRuntime.platform !== 'desktop') return 'web' as const
  const host = typeof navigator === 'undefined' ? '' : `${navigator.platform} ${navigator.userAgent}`
  if (/windows|win32|win64/i.test(host)) return 'windows' as const
  if (/linux/i.test(host)) return 'linux' as const
  return 'other' as const
})()
const workbench = appRuntime.workbench
const transport = appRuntime.transport
const projectClient = appRuntime.projectClient || createCoreProjectClient(transport)
// user:“右键弹窗与右键成果一致”+(所有引用共享当前连接和工作目录)。
provide('lamtools-reference-transport', transport)
provide('lamtools-reference-root', () => activeProject.value?.workRoot || '')
provide('lamtools-reference-notice', (message: string) => setRuntimeStatus(message))
// Remote deliverables use the established transfer receipt + native save picker.
// A cancelled picker retains the exact receipt so retry never retransfers bytes.
const referenceSaveReceipts = new Map<string, { id: string; received: boolean }>()
provide('sunday-question-submit', async (payload: Parameters<typeof handleQuestionSubmit>[0]) => {
  if (!isProtagonistSession(activeSessionId.value || '')) throw new Error('会话已切换，请返回 Sunday 后重试')
  await handleQuestionSubmit(payload)
})
provide('sunday-reference-save', async (path: string) => {
  const peer = appRuntime.capabilities.remote?.peer
  if (appRuntime.platform !== 'mobile' || !peer) return 'unavailable' as const
  const source = deviceFileTransfer(invoke, peer)
  const key = JSON.stringify([peer, path])
  const attempt = referenceSaveReceipts.get(key) || { id: source.newId(), received: false }
  referenceSaveReceipts.set(key, attempt)
  if (!attempt.received) { await source.downloadHost(path, attempt.id, new AbortController().signal); attempt.received = true }
  const result = await source.save(attempt.id)
  if (result === 'saved') referenceSaveReceipts.delete(key)
  return result
})

const connectionErrorToastGate = createCoreConnectionErrorToastGate({
  isConnected: () => workbench.connectionState.value === 'open',
})
watch(workbench.connectionState, (state) => connectionErrorToastGate.onConnectionState(state), { immediate: true })
onUnmounted(() => connectionErrorToastGate.dispose())

// user:“显示和电脑断联了”+(隧道断了要看得见：以前这个标记永远写「在电脑上运行」，
// 断线和正常时一模一样，用户只能靠自己发现消息发不出去)。
const remoteWasOpen = ref(false)
const remoteLinkDown = ref(false)
let remoteLinkTimer: number | null = null
let remoteLinkDownSince = 0
watch(workbench.connectionState, (state) => {
  if (!appRuntime.capabilities.remote) return
  if (state === 'open') {
    remoteWasOpen.value = true
    if (remoteLinkTimer !== null) window.clearTimeout(remoteLinkTimer)
    remoteLinkTimer = null
    remoteLinkDownSince = 0
    remoteLinkDown.value = false
    return
  }
  // user:“短暂断线尽量无感（不弹提示），持续异常才轻量提示”+(换网、切后台回来、
  // 对端重启通常几秒内就能连回去；这期间不该冒一句断线。阈值与重连策略共用一份，
  // 两处各写一个数字迟早会说两套话)。
  if (remoteLinkTimer !== null) return
  remoteLinkDownSince = Date.now()
  remoteLinkTimer = window.setTimeout(() => {
    remoteLinkTimer = null
    if (shouldNotify(Date.now() - remoteLinkDownSince)) remoteLinkDown.value = true
  }, NOTICE_AFTER_MS)
}, { immediate: true })
onUnmounted(() => {
  if (remoteLinkTimer !== null) window.clearTimeout(remoteLinkTimer)
})

async function requestJson<T = unknown>(
  path: string,
  options: { method?: string; body?: unknown; headers?: Record<string, string> } = {},
): Promise<T> {
  return await appRuntime.requestJson<T>(path, {
    method: options.method || 'GET',
    headers: options.headers || (options.body === undefined ? undefined : { 'Content-Type': 'application/json' }),
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  })
}

const projects = ref<CoreProject[]>([])
const sessions = workbench.sessions
const activeSessionId = workbench.activeSessionId
const historyLoadingSessionId = ref<string | null>(null)
const snapshot = workbench.snapshot
const lastWorkbenchEvent = workbench.lastEvent
usePreferenceSync(appRuntime.requestRpc, workbench.connectionState, lastWorkbenchEvent)
const composerText = workbench.composerText
const composerCursor = workbench.composerCursor
const composerTextareaEl = ref<ComposerEditorHandle | null>(null)
const dictationPanel = ref<HTMLElement | null>(null)
const dictating = ref(false)
const dictationPreview = ref('')
// user:“自己思考什么时候输入栏变胶囊，输入后要不要换回去”+(只在还没开始写的时候收成
// 单行胶囊：点进去或开始输入立刻换回完整形态，清空并失焦后再收回。)
const composerFocused = ref(false)
function syncComposerFocus(): void {
  const active = document.activeElement
  composerFocused.value = active instanceof Element
    && Boolean(active.closest('[data-ui-id="shell.composer"]'))
}
const composerErrorText = ref('')

// Status/error notifications go through the global toast service (single
// queue, auto-expiry per kind, dismissible) instead of the shell's two fixed
// slots — the old path left several error sources pinned forever.
function setRuntimeStatus(text: string, duration = 3000) {
  showToast('notice', text, duration)
}

const loadError = ref<string | null>(null)

function setLoadError(text: string) {
  loadError.value = text
}

// user:“做完了还是在这转啊”“也没有弹窗提示”“只有点进去才知道已经完成任务了”
// +(后台会话完成后立刻停转圈并弹一条可点击的提示——详见这个组合函数的验收测试。)
useSessionCompletionNotices({
  sessions,
  activeSessionId,
  openSession: selectSession,
  refreshSessions,
})

// user:“我不是说这个胶囊放在屏幕的最上方，紧贴屏幕上面吗？还有那个流光边框”+
// (胶囊和流光画在覆盖层窗口里，主窗口只留开合联动，不再自己画一条贴在应用窗口上的条。)
useComputerUseOverlay()

const showProjectCreate = ref(false)
const projectCreateLoading = ref(false)
const projectCreateError = ref('')
const showProjectPicker = ref(false)
const selectedProjectId = ref<string | null>(null)
const projectNameDraft = ref('')
const projectActionLoading = ref(false)
const projectActionError = ref('')

const RECENT_PROJECTS_STORAGE_KEY = 'lamtools-core.recent-projects'
const recentProjectOpenings = ref<CoreRecentProject[]>(readRecentProjectOpenings())

function readRecentProjectOpenings(): CoreRecentProject[] {
  try {
    const raw = window.localStorage.getItem(RECENT_PROJECTS_STORAGE_KEY)
    const parsed = raw ? JSON.parse(raw) : []
    if (!Array.isArray(parsed)) return []
    return parsed.flatMap((entry): CoreRecentProject[] => (
      entry
      && typeof entry.id === 'string'
      && typeof entry.openedAt === 'string'
        ? [{
            id: entry.id,
            name: typeof entry.name === 'string' ? entry.name : t("未命名项目"),
            workRoot: typeof entry.workRoot === 'string' ? entry.workRoot : '',
            openedAt: entry.openedAt,
          }]
        : []
    )).slice(0, 6)
  } catch {
    return []
  }
}

function rememberRecentProject(project: CoreProject): void {
  const nextEntry: CoreRecentProject = {
    id: project.id,
    name: project.name,
    workRoot: project.workRoot,
    openedAt: new Date().toISOString(),
  }
  recentProjectOpenings.value = [
    nextEntry,
    ...recentProjectOpenings.value.filter((entry) => entry.id !== project.id),
  ].slice(0, 6)
  try {
    window.localStorage.setItem(RECENT_PROJECTS_STORAGE_KEY, JSON.stringify(recentProjectOpenings.value))
  } catch {
    // Recent projects are a convenience only; a restricted storage context
    // must never stop the workspace from opening a project.
  }
}
const agentsProjectId = ref<string | null>(null)
const agentsContent = ref('')
const agentsLoading = ref(false)
const agentsSaving = ref(false)
const agentsError = ref('')
const shellRef = ref<InstanceType<typeof WorkspaceShell> | null>(null)

function toggleProjectSidebar() {
  // user:“broswer内的左侧栏有什么用吗？”+(会话侧栏只在 Agent 可用，Browser 用标签管理打开的内容)。
  if (appRuntime.platform !== 'mobile' && workspace.state.layout === 'browser') return
  shellRef.value?.toggleLeftDrawer()
}

// user:“agent主界面向下移出，会话栏向左移出”+(手动切换及打开 Browser 应用共用退场，再提交目标布局)。
function changeDesktopWorkspace(target: WorkspaceLayout, action: () => void) {
  const from = workspace.state.layout
  const initialPage = fullAreaView.value
  const apply = () => {
    if (fullAreaView.value !== initialPage) return
    action()
  }
  if (appRuntime.platform === 'mobile' || !shellRef.value || initialPage) apply()
  else void shellRef.value.switchWorkspaceLayout(from, target, apply)
}
function selectDesktopLayout(target: WorkspaceLayout) {
  changeDesktopWorkspace(target, () => workspace.setLayout(target))
}
const settingsStorageKey = 'lamtools.core.ui'
/** Section the settings surface opens on; the rail's account entry targets it. */
const settingsSection = ref<string | undefined>(undefined)
const settingsPairOnOpen = ref(false)
const requestedLocalModelView = ref(false)
const composerModelCreate = ref<{ providerId?: string } | null>(null)
const requestedDeviceDesktop = ref('')
const settingsRef = ref<{ requestNavigation: (proceed: () => void) => void; requestSection: (id: string) => void; handleMobileBack: () => boolean } | null>(null)
const projectSettingsRef = ref<{ requestNavigation: (proceed: () => void) => void; requestSection: (id: string) => void } | null>(null)
// 整版界面状态：搜索 / 资料库 / 定时任务 互斥地占住聊天区域，返回或 Esc 退出；
// 打开同一个入口相当于退出（与旧浮层的开合直觉一致）。
type FullAreaViewId = 'library' | 'direct' | 'search' | 'arrange' | 'settings' | 'plugins' | 'account' | 'project' | 'plugin' | 'remote-desktop'
const fullAreaView = ref<FullAreaViewId | null>(null)
watch([fullAreaView, settingsSection], ([view, section]) => {
  if (view !== 'settings' || section !== 'account') settingsPairOnOpen.value = false
  if (view !== 'settings' || section !== 'models') {
    composerModelCreate.value = null
    requestedLocalModelView.value = false
  }
  if (view !== 'remote-desktop') requestedDeviceDesktop.value = ''
})
// user:“返回不可用，我被困在设置页面了”+(系统返回先关整版界面，界面没得关才交给后台)。
function handleSystemBack(event: Event): void {
  // user:“你来做 UI 吧，以易用/美观为第一性，深度重做”+(宿主弹窗先处理返回，底下的页面不跳转)。
  if (event.defaultPrevented || props.mobileDialogOpen) return
  // This listener may have been registered before a settings child. Handle
  // app-owned top-layer decisions before navigating the underlying page.
  const decision = topSundayDialog()
  if (decision) {
    event.preventDefault()
    event.stopImmediatePropagation()
    decision.dispatchEvent(new Event('cancel', { cancelable: true }))
    return
  }
  const backgroundHelp = Array.from(document.querySelectorAll<HTMLButtonElement>('.mc-background-help[aria-expanded="true"]'))
    .find(button => button.getClientRects().length > 0)
  if (backgroundHelp) {
    event.preventDefault()
    backgroundHelp.click()
    backgroundHelp.focus()
    return
  }
  // L3 会话信息页 / 重命名表单开着：先关它们。
  if (mobileRenameSessionId.value) {
    event.preventDefault()
    mobileRenameSessionId.value = null
    return
  }
  if (mobileSessionSettingsOpen.value) {
    event.preventDefault()
    mobileSessionSettingsOpen.value = false
    return
  }
  // 环境/项目面板开着：先关面板。
  if (mobileContextOpen.value) {
    event.preventDefault()
    mobileContextOpen.value = false
    return
  }
  /* user:“返回手势先关闭键盘或临时面板，再返回上一层”+
     (手机端在会话详情按返回先回到会话列表，不会直接退到后台)。 */
  if (appRuntime.platform === 'mobile' && mobileChatSurface.value === 'detail' && !fullAreaView.value) {
    event.preventDefault()
    mobileChatSurface.value = 'list'
    return
  }
  // user:“我希望任何时候不存在卡在某个界面退不出去的情况”+(返回按层退：
  // 分屏 → 整版界面 → 交给宿主退到后台，任何一层都不会把人关住)。
  if (appRuntime.platform === 'mobile' && splitEnabled.value) {
    event.preventDefault()
    closeMobileSplit()
    return
  }
  if (!fullAreaView.value) return
  event.preventDefault()
  onFullAreaBack()
}
function closeMobileSplit(): void {
  for (const pane of Object.keys(workspace.state.panes)) workspace.closePane(pane)
}
onMounted(() => window.addEventListener('sunday:back', handleSystemBack))
onUnmounted(() => window.removeEventListener('sunday:back', handleSystemBack))
// user:“内容没有为上方标题栏让位（会与手机上方的 bar 重叠）”+(手机上的整版界面顶上是
// 浮动的返回键，内容让出这一条，连同状态栏一起让)。
const fullAreaMobileHeadStyle = computed(() => ({
  '--full-area-head-inset': appRuntime.platform === 'mobile' && fullAreaView.value
    ? ['arrange', 'library', 'settings'].includes(fullAreaView.value)
      ? 'var(--native-safe-area-top, 0px)'
      : 'calc(var(--native-safe-area-top, 0px) + 46px)'
    : '0px',
}))
// user:“实现这个插件，也正好实验我们的新插件架构”+(主界面与分屏使用相同的自绘页面加载器；服务不属于页面)。
const mainPluginPage = ref<PluginPageEntry | null>(null)
const mainPluginTab = computed<SplitTab | null>(() => mainPluginPage.value ? {
  id: 'main-plugin-page', kind: 'plugin', title: mainPluginPage.value.title,
  resource: pluginPageKey(mainPluginPage.value.plugin, mainPluginPage.value.id), root: currentWorkRoot(),
} : null)
function openMainPluginPage(page: PluginPageEntry, onOpen?: (tabId: string) => void) {
  requestSettingsNavigation(() => {
    if (appRuntime.platform !== 'mobile') {
      // user:“全部都变成browser统一为browser的标签页”+(插件导航复用主区标签，切走时保留页面和项目绑定)。
      changeDesktopWorkspace('browser', () => {
        fullAreaView.value = null
        const tab = workspace.openPluginPage(page, undefined, { browser: true })
        if (tab) onOpen?.(tab.id)
      })
      return
    }
    mainPluginPage.value = page
    fullAreaView.value = 'plugin'
  })
}
function openRelatedPluginPage(target: { plugin: string; id: string }) {
  // user:“同时将easy net从插件变成正式功能”+(以前的快捷入口仍能导航到正式应用)。
  if (isEasyNetPage(target)) { void openEasyNet(target.id); return }
  const page = contributionState().pages.find(page => page.plugin === target.plugin && page.id === target.id)
  if (page) openMainPluginPage(page)
}
async function openEasyNet(id: string = EASYNET_PAGE.id, modelDownloadGid?: string) {
  if (appRuntime.platform === 'mobile') return
  if (!contributionState().loaded) await ensureContributions(requestConfigOperation)
  let requested = ''
  if (id === EASYNET_PAGE.id) {
    try { requested = sessionStorage.getItem('easynet:page') || '' } catch { /* Legacy storage may be unavailable. */ }
  }
  const pages = contributionState().pages.filter(page => page.plugin === EASYNET_PAGE.plugin)
  const direct = legacyEasyNetTarget(requested || (id === EASYNET_PAGE.id ? null : id))
  const entry = direct && pages.find(page => page.id === direct.id)
  if (entry) {
    if (requested) {
      try { sessionStorage.removeItem('easynet:page') } catch { /* The route has already been chosen. */ }
    }
    openMainPluginPage(entry, modelDownloadGid ? tabId => pointToLocalModelDownload(modelDownloadGid, tabId) : undefined)
    return
  }
  const legacy = pages.find(page => page.id === EASYNET_PAGE.id)
  if (legacy) {
    // One-way compatibility for old shortcuts and an older restored plugin catalog.
    if (direct && !requested) {
      try { sessionStorage.setItem('easynet:page', direct.id === 'network-dns' ? 'network' : direct.id) } catch { /* Optional. */ }
    }
    openMainPluginPage(legacy)
    window.dispatchEvent(new Event('sunday:network-plugin-page'))
    return
  }
  showToast('error', t('EasyNet 暂不可用，请检查 Sunday 的网络服务'))
}
// user:“该修就修，不用停下”+(主界面插件链接也使用挂载时绑定的项目打开文件)。
async function openMainPluginFile(path: string, scope: {workRoot: string; projectId?: string; sessionId?: string}) {
  if (!contributionState().loaded) await ensureContributions(requestConfigOperation)
  const page = findPluginFilePage(contributionState().pages, path)
  if (page) { workspace.openPluginPage(page, undefined, { ...scope, filePath: path }); return true }
  // user:“分屏预览器不支持图片吗？”+(富媒体与 Office 文档按类型进预览器，文本仍用编辑器)。
  if (openFileInSplit(workspace, path, scope)) return true
  void openFileWithDefaultApp(transport, path, scope.workRoot)
  return false
}

// user:“把库和easy file统合到一起”+(在资料库点项目文件时，沿用已有的编辑、预览和默认应用打开方式)。
async function openLibraryProjectFile(path: string, scope: { workRoot: string; projectId?: string }) {
  try {
    const openedInWorkspace = await openMainPluginFile(path, scope)
    if (openedInWorkspace && fullAreaView.value === 'library') {
      workspace.show()
      closeFullArea()
    }
  } catch (error) {
    showToast('error', messageFromError(error))
  }
}
function onPluginPageRequest(event: Event) {
  const target = (event as CustomEvent<{ plugin?: string; id?: string }>).detail
  if (target && typeof target.plugin === 'string' && typeof target.id === 'string') openRelatedPluginPage({ plugin: target.plugin, id: target.id })
}
onMounted(() => window.addEventListener('sunday:open-plugin-page', onPluginPageRequest))
onBeforeUnmount(() => window.removeEventListener('sunday:open-plugin-page', onPluginPageRequest))
function onLocalModelDownload(event: Event) {
  const gid = (event as CustomEvent<{ gid?: string }>).detail?.gid
  if (appRuntime.platform === 'desktop' && typeof gid === 'string' && gid) void openEasyNet('transfer', gid)
}
let localChatOpening = false
async function openLocalModelChat(event: Event) {
  const detail = (event as CustomEvent<{
    item: { engine: string; model: string; ref: string; port: number };
    resolve: () => void; reject: (error: Error) => void
  }>).detail
  if (appRuntime.platform !== 'desktop' || !detail?.item) return
  event.preventDefault()
  if (localChatOpening) { detail.reject(new Error(t('正在创建对话'))); return }
  localChatOpening = true
  try {
    const item = detail.item
    await loadModelOptions()
    const providers = new Set(availableProviders.value.filter(provider =>
      provider.extra?.local_runtime === item.engine &&
      (item.engine === 'external' ? provider.base_url === 'http://127.0.0.1:' + item.port + '/v1'
        : provider.extra?.local_ref === item.ref)).map(provider => provider.id))
    const model = availableModels.value.find(model => !model.catalog_alias_of && model.enabled !== false &&
      providers.has(model.provider_id || '') && model.model_id === item.model)
    if (!model) throw new Error(t('未找到已启用的本地模型，请刷新目录后重试。'))
    const project = projects.value.find(p => p.id === selectedProjectId.value) || ordinaryProjects.value[0]
    if (!project) throw new Error(t('请先创建一个项目，再开始对话。'))
    const session = await projectWorkspace.createProjectSession(project.id, { openSession: false })
    if (!session) throw new Error(t('未能创建新会话，请重试。'))
    showAgentForSession()
    await selectSession(session.id)
    executionControls.selectModel(model.id)
    fullAreaView.value = null
    detail.resolve()
  } catch (cause) {
    detail.reject(cause instanceof Error ? cause : new Error(messageFromError(cause)))
  } finally { localChatOpening = false }
}
function onReturnToLocalModel() {
  if (!localModelDownloadFocus.value) return
  localModelDownloadFocus.value = null
  requestedLocalModelView.value = true
  openSettings('models')
}
onMounted(() => {
  window.addEventListener('sunday:local-model-download', onLocalModelDownload)
  window.addEventListener('sunday:local-model-chat', openLocalModelChat)
  window.addEventListener('sunday:local-model-download-back', onReturnToLocalModel)
})
onBeforeUnmount(() => {
  window.removeEventListener('sunday:local-model-download', onLocalModelDownload)
  window.removeEventListener('sunday:local-model-chat', openLocalModelChat)
  window.removeEventListener('sunday:local-model-download-back', onReturnToLocalModel)
  localModelDownloadFocus.value = null
})

// user:“「我的设备」只放跳转链接到现有设备连接页”+(插件用同一个窗口事件请求整版页面，宿主只接受白名单，避免插件随手切走界面)。
const OPEN_APP_PAGE_ALLOWED: FullAreaViewId[] = ['account', 'library', 'settings', 'direct', 'arrange', 'search', 'plugins', 'project']
function onOpenAppPage(event: Event) {
  const view = (event as CustomEvent<{ view?: string }>).detail?.view
  if (view === 'easynet') { void openEasyNet(); return }
  if (typeof view === 'string' && (OPEN_APP_PAGE_ALLOWED as string[]).includes(view)) openFullArea(view as FullAreaViewId)
}
onMounted(() => window.addEventListener('sunday:open-app-page', onOpenAppPage))
onBeforeUnmount(() => window.removeEventListener('sunday:open-app-page', onOpenAppPage))

// user:“页面打不开时给一句能照着做的下一步”+(浏览器只发请求，诊断由 EasyNet 做，结论原样回传)。
async function onEasyNetDiagnoseRequest(event: Event) {
  const detail = (event as CustomEvent<{ requestId?: string; target?: string }>).detail
  const requestId = String(detail?.requestId || '')
  const target = String(detail?.target || '').trim()
  if (!requestId || !target) return
  try {
    const result = (await appRuntime.requestRpc('easynet.diagnose', { target, port: 443, kind: 'basic' })) as
      | { report?: { conclusion?: { text?: string; suggestion?: string } } }
      | undefined
    const conclusion = result?.report?.conclusion || {}
    window.dispatchEvent(
      new CustomEvent('sunday:easynet-diagnose-result', {
        detail: { requestId, ok: true, text: conclusion.text || '', suggestion: conclusion.suggestion || '' },
      }),
    )
  } catch (error) {
    window.dispatchEvent(
      new CustomEvent('sunday:easynet-diagnose-result', {
        detail: { requestId, ok: false, suggestion: messageFromError(error) },
      }),
    )
  }
}
onMounted(() => window.addEventListener('sunday:easynet-diagnose-request', onEasyNetDiagnoseRequest))
onBeforeUnmount(() => window.removeEventListener('sunday:easynet-diagnose-request', onEasyNetDiagnoseRequest))

// user:“完成能打开”+(浏览器下载条里的「打开」交给系统默认程序，路径来自 EasyNet 快照)。
async function onEasyNetDownloadOpen(event: Event) {
  const path = String((event as CustomEvent<{ path?: string }>).detail?.path || '').trim()
  if (!path) return
  const opened = await openFileWithDefaultApp(transport, path)
  if (!opened) showToast('error', '打不开这个文件，可能已经被移动或删除')
}
onMounted(() => window.addEventListener('sunday:easynet-download-open', onEasyNetDownloadOpen))
onBeforeUnmount(() => window.removeEventListener('sunday:easynet-download-open', onEasyNetDownloadOpen))

// user:“接管开关默认关闭，只有前端确认 EasyNet 就绪才打开”+(不可用时浏览器完全退回原生下载)。
const browserDownloadHandoff = useBrowserDownloadHandoff({
  requestRpc: (method, params) => appRuntime.requestRpc(method, params || {}),
  toast: (kind, text, duration) => showToast(kind, text, duration),
})
function refreshBrowserTakeover() { void browserDownloadHandoff.syncTakeover() }

// user:“EasyNet 开了加速，浏览器立刻用上”+(只把出口告诉浏览器；已打开网页要重开才生效，这件事如实提示)。
async function pushBrowserNetworkState() {
  try {
    const status = (await appRuntime.requestRpc('easynet.status', {})) as
      | { accelerator?: { running?: boolean; port?: number } }
      | undefined
    const accelerator = status?.accelerator
    const port = Number(accelerator?.port || 0)
    const running = Boolean(accelerator?.running) && port > 0
    await browserNetworkState(running ? 'accelerator' : 'system', running ? `127.0.0.1:${port}` : '')
  } catch {
    // 插件不可用或没启动时保持系统代理，不猜一个不存在的端口。
  }
}
onMounted(() => { void browserDownloadHandoff.start() })
onMounted(() => window.addEventListener('sunday:easynet-network-changed', refreshBrowserTakeover))
onMounted(() => window.addEventListener('sunday:easynet-network-changed', () => { void pushBrowserNetworkState() }))
onMounted(() => { void pushBrowserNetworkState() })
onBeforeUnmount(() => browserDownloadHandoff.stop())
onBeforeUnmount(() => window.removeEventListener('sunday:easynet-network-changed', refreshBrowserTakeover))

// user:“第一次搜索建 agent-browser 分屏，之后 Agent 的标签都进这块”+
// (Agent 从 Core 开的标签：前端不认识它 → 收养进 agent-browser 屏，并补上原生映射，
//  后面的矩形同步/点击输入/状态事件才有归属。用户自己开的标签不走这条事件)。
function onAgentBrowserTab(event: Event): void {
  const detail = (event as CustomEvent<{ tab?: string; url?: string; opener?: string }>).detail
  if (!detail) return
  const native = String(detail.tab ?? '')
  if (!native || splitTabForNative(native)) return
  // user:“点 e26 其实**成功开了新标签页**”+(把点击新开的标签放回来源分屏，绑定已创建的原生页)。
  const opener = detail.opener ? splitTabForNative(detail.opener) : undefined
  const url = String(detail.url ?? '')
  const adopted = workspace.addAgentBrowserTab(url, '', opener)
  if (adopted) {
    bindBrowserTab(adopted.id, native)
    // user:“网页搜索时不应该去自动跳到分屏，而是收进标签页抽屉”+(Agent 开的页只进抽屉：
    // 记成“安静页”，让新增标签的自动换页跳过它，用户的会话继续留在眼前)。
    mobileQuietTabIds.add(adopted.id)
  }
}

onMounted(() => window.addEventListener('sunday:browser-agent-tab', onAgentBrowserTab))
onBeforeUnmount(() => window.removeEventListener('sunday:browser-agent-tab', onAgentBrowserTab))

// Rust 侧关标签 → 收掉对应分屏标签；null 表示这不是 Rust 事件（如占位），直接忽略。
let stopBrowserClosed: (() => void) | null = null
if (isTauri()) void listen<{ tab?: string }>('lamtools://browser-closed', ({ payload }) => {
  const native = String(payload?.tab ?? '')
  if (!native) return
  const splitId = splitTabForNative(native)
  if (!splitId) return
  forgetBrowserTab(splitId)
  const place = workspace.placementOf(splitId)
  const entry = workspace.tabs.value.find(item => item.tab.id === splitId)
  if (!place || !entry) return
  workspace.closeTab(place.kind === 'area' ? place.areaId : 'float', entry.tab)
}).then(unlisten => { stopBrowserClosed = unlisten }).catch(error => console.warn('Browser close event unavailable', error))
onBeforeUnmount(() => { stopBrowserClosed?.() })
const showSearch = computed(() => fullAreaView.value === 'search')
const showArrange = computed(() => fullAreaView.value === 'arrange')
const showLibrary = computed(() => fullAreaView.value === 'library')
const showSettings = computed(() => fullAreaView.value === 'settings')
const showPlugins = computed(() => fullAreaView.value === 'plugins')
const showAccount = computed(() => fullAreaView.value === 'account')
const showProjectView = computed(() => fullAreaView.value === 'project')
// 设置 / 插件打开时会话栏不收起：让给整版界面当左侧竖排导航（页名顶替模式位）。
const sidebarNavView = computed<'settings' | 'plugins' | 'project' | null>(() => {
  if (appRuntime.platform === 'mobile') return null
  const view = fullAreaView.value
  if (view === 'settings' || view === 'plugins' || view === 'project') return view
  return null
})
// 会话栏顶部那个位置显示的页名（与竖排导航同一族）。
const sidebarNavTitle = computed(() => {
  switch (sidebarNavView.value) {
    case 'settings':
      return t("设置")
    case 'plugins':
      return t("插件")
    case 'project':
      return t("项目")
    default:
      return ''
  }
})
const libraryRefreshTick = ref(0)
// 定时任务 / 资料库的内部子页通过 heading 上报顶部标题；组件卸载即失效，避免残留面包屑。
const arrangeHeading = ref<{ title: string; subtitle: string } | null>(null)

const arrangeRef = ref<{ handleBack?: () => boolean } | null>(null)
const libraryHeading = ref<{ title: string; subtitle: string } | null>(null)
const libraryRef = ref<{ handleBack?: () => boolean; requestNavigation?: (proceed: () => void) => void } | null>(null)
watch(showArrange, (active) => {
  if (!active) arrangeHeading.value = null
})
watch(showLibrary, (active) => {
  if (!active) libraryHeading.value = null
})
// 顶部标题（整版界面）：标题与说明跟着当前界面走，不再停留在会话标题上。
const fullAreaHeading = computed<{ title: string; subtitle: string }>(() => {
  switch (fullAreaView.value) {
    case 'plugin': return { title: mainPluginPage.value?.title || t('插件'), subtitle: '' }
    case 'search':
      return { get title() { return t("搜索") }, get subtitle() { return t("跨项目查找会话、消息、方案与文件。") } }
    case 'library':
      return libraryHeading.value ?? { get title() { return t("资料库") }, get subtitle() { return t("资料 / 记忆 / 方案 — 一个入口三块内容。") } }
    // user:“实现，先读现在的模型配置与管理的代码，尽可能复用，如果代码与需求不匹配，咋考虑新增功能”
    // +(调用台的标题说清楚它与聊天不同：直接调用，不进对话流程。)
    case 'direct':
      return { get title() { return t("调用台") }, get subtitle() { return t("直接调用模型，参数与结果都在这一页，历史可回看。") } }
    case 'arrange':
      return arrangeHeading.value ?? { get title() { return t("定时任务") }, get subtitle() { return t("按计划运行任务，或在需要时随时执行。") } }

    case 'settings':
      return { get title() { return t("设置") }, get subtitle() { return t("模型与供应商、外观主题、工具权限等应用配置。") } }
    case 'plugins':
      return { get title() { return t("插件") }, get subtitle() { return t("管理已安装的插件，开关它们带来的界面与工具。") } }
    case 'account':
      return { get title() { return t("远程连接") }, get subtitle() { return t("手机与本机的连接、已配对设备与任务在哪一端执行。") } }
    case 'project':
      return { get title() { return t("项目") }, get subtitle() { return t("项目作用域的元信息与 AGENTS.md 指令。") } }
    default:
      return { title: '', subtitle: '' }
  }
})
// 整版界面的返回键：定时任务 / 资料库内部先回上一层，其余直接退出整版视图。
const mobileMoreChild = ref<'library' | 'arrange' | null>(null)
function openFromMobileMore(page: 'library' | 'arrange'): void {
  requestSettingsNavigation(() => {
    mobileMoreChild.value = page
    fullAreaView.value = page
  })
}
function onFullAreaBack(): void {
  // user:“插件与远程收进设置”+(从设置里打开插件页，返回还回设置，不把人丢回聊天)。
  if (showPlugins.value && pluginsBackToSettings.value) {
    pluginsBackToSettings.value = false
    openSettings()
    return
  }
  if (showArrange.value && arrangeRef.value?.handleBack?.()) return
  if (showLibrary.value && libraryRef.value?.handleBack?.()) return
  if (showSettings.value && settingsRef.value?.handleMobileBack()) return
  closeFullArea()
}
function openFullArea(view: FullAreaViewId): void {
  if (appRuntime.platform !== 'mobile' && isBrowserAppPage(view)) {
    openBrowserAppPage(view)
    return
  }
  requestSettingsNavigation(() => { mobileMoreChild.value = null; fullAreaView.value = fullAreaView.value === view ? null : view })
}

// user:“我想要将定时任务/设置/插件/插件页面/库 全部都变成browser统一为browser的标签页”+(所有桌面普通入口走同一个工作区动作)。
const browserPageTitles = { arrange: '定时任务', settings: '设置', plugins: '插件', library: '资料库', 'remote-desktop': '远程桌面' } as const
type BrowserAppPage = keyof typeof browserPageTitles
function isBrowserAppPage(view: string): view is BrowserAppPage {
  return Object.hasOwn(browserPageTitles, view)
}
function openBrowserAppPage(view: BrowserAppPage): void {
  requestSettingsNavigation(() => {
    changeDesktopWorkspace('browser', () => {
      fullAreaView.value = null
      workspace.openBrowserTab('page', view, t(browserPageTitles[view]))
    })
  })
}

// user:“右侧栏上方所有项均收进broswer后就删掉右侧栏吧”+(应用、会话工具和插件共用左上角工作区菜单)。
const browserToolModules = useWorkspaceToolModules(() => ({
  projectId: activeProjectId.value,
  workRoot: activeProject.value?.workRoot || null,
  sessionId: activeSessionId.value,
  requestRpc: requestConfigOperation,
  messages: messages.value,
  taskPlan: snapshot.value?.core?.task_plan,
  contextWindow: executionControls.activeModel.value?.context_window,
  processSignal: lastWorkbenchEvent.value,
  pluginContributions: activePluginSidebarContributions.value,
  hiddenSubAgentIdentities: dismissedSubAgentIdentities.value,
  memberStatuses: sessionActivity.value.memberStatuses,
  memberStatusRecords: sessionActivity.value.memberStatusRecords,
  subAgentDurableRecords: effectiveSubAgentRecords.value,
}), { openSubAgent: openSubAgentPane, deleteSubAgent: deleteSubAgentRun }, true)
// user:“新标签页这里下方加上那几个浏览器项”+(首页快捷入口与工作区菜单共享标签路由)。
const browserHomeShortcuts = computed<BrowserHomeShortcuts>(() => {
  const layoutItems = [
    { id: 'arrange', icon: CalendarClock },
    { id: 'settings', icon: Settings },
    // user:“现在的插件图标太丑了，你自绘一个吧”+(新标签页和菜单共用自绘插件图标)。
    { id: 'plugins', icon: PluginIcon },
    { id: 'library', icon: LibraryBig },
  ] as const
  return {
    apps: [
      ...layoutItems.map(({ id, icon }) => ({ id, label: t(browserPageTitles[id]), icon, action: () => openBrowserAppPage(id) })),
      ...EASYNET_DIRECT_PAGES.filter(entry =>
        contributionState().pages.some(page => page.plugin === EASYNET_PAGE.plugin && page.id === entry.id)
        || (!contributionState().loaded && commandShellPlatform === 'windows')
        || (contributionState().pages.some(page => page.plugin === EASYNET_PAGE.plugin && page.id === EASYNET_PAGE.id)
          && !contributionState().pages.some(page => page.plugin === EASYNET_PAGE.plugin && page.id !== EASYNET_PAGE.id)),
      ).map(entry => ({
        id: `easynet:${entry.id}`, label: t(entry.label), icon: entry.icon,
        action: () => { void openEasyNet(entry.id) },
      })),
      // user:“希望sunday能够实现远程控制的功能”+(Windows 桌面用户从 Browser 应用直接连接)。
      ...(commandShellPlatform === 'windows'
        ? [{ id: 'remote-desktop', label: t(browserPageTitles['remote-desktop']), icon: Monitor, action: () => openBrowserAppPage('remote-desktop') }]
        : []),
    ],
    plugins: contributionState().pages.filter(page => page.navigation && !isEasyNetPage(page)).map(page => ({
      id: `${page.plugin}:${page.id}`, label: page.title, icon: PluginIcon, action: () => openMainPluginPage(page),
    })),
  }
})
const browserWorkspaceMenu = computed<ContextMenuEntry[]>(() => {
  const { apps, plugins } = browserHomeShortcuts.value
  const menuEntry = (item: BrowserHomeShortcuts['apps'][number]) => ({
    ...item, attributes: { 'data-browser-menu-entry': item.id },
  })
  const items: ContextMenuEntry[] = [
    { type: 'label', label: t('Browser 应用') },
    ...apps.map(menuEntry),
    {
      type: 'submenu', label: t('会话工具'), attributes: { 'data-browser-menu-group': 'tools' },
      children: browserToolModules.value.map(module => ({
        id: module.id, label: module.title, icon: module.icon,
        attributes: { 'data-browser-menu-entry': `tool:${module.id}` },
        // user:“会话工具正常用分屏打开，不需要直接切到broswermode”+(菜单直接打开分屏，保留当前页面)。
        action: () => {
          if (!fullAreaView.value) return void workspace.openToolSplit(module.id, module.title)
          requestSettingsNavigation(() => {
            if (workspace.openToolSplit(module.id, module.title)) fullAreaView.value = null
          })
        },
      })),
    },
  ]
  if (plugins.length) items.push({
    type: 'submenu', label: t('插件页面'), attributes: { 'data-browser-menu-group': 'plugin-pages' },
    children: plugins.map(menuEntry),
  })
  return items
})
function closeFullArea(): void {
  requestSettingsNavigation(() => {
    if (appRuntime.platform === 'mobile' && mobileMoreChild.value && fullAreaView.value === mobileMoreChild.value) {
      mobileMoreChild.value = null
      settingsSection.value = undefined
      settingsPairOnOpen.value = false
      fullAreaView.value = 'settings'
      return
    }
    mobileMoreChild.value = null
    fullAreaView.value = null
  })
}
function requestSettingsNavigation(proceed: () => void): void {
  if (showSettings.value && settingsRef.value) settingsRef.value.requestNavigation(proceed)
  else if (showProjectView.value && projectSettingsRef.value) projectSettingsRef.value.requestNavigation(proceed)
  else if (showLibrary.value && libraryRef.value?.requestNavigation) libraryRef.value.requestNavigation(proceed)
  else proceed()
}

// user:“主导航入口：点击直接开一块分屏并创建浏览器标签（已有分屏则激活/聚焦那块屏，不重复建）”+
// (入口只做一件事：把「开浏览器」翻成布局动作；失败一律回一句可读原因，不留点了没反应的按钮)。
let disposeBrowserEntry: (() => void) | null = null
// user:“浏览器/悬浮浏览器从其中删除，已有其它入口”+
// (竖栏不再有这两枚，本文件只保留打开动作给快捷键与命令面板复用)。
function browserTabTitle(url: string): string {
  if (!url) return t('浏览器')
  try { return new URL(url).hostname || t('浏览器') } catch { return t('浏览器') }
}
function openBrowserTarget(target: { url: string; title?: string; reuse?: boolean }): { ok: boolean; reason: string } {
  const url = String(target.url || '')
  const title = target.title || browserTabTitle(url)
  if (appRuntime.platform !== 'mobile') {
    // user:“全部都变成browser统一为browser的标签页”+(网页链接与内置页面共用 Browser 主标签栏)。
    let result = { ok: true, reason: '' }
    requestSettingsNavigation(() => {
      fullAreaView.value = null
      const main = workspace.state.panes.main
      const current = main?.tabs.find(tab => tab.id === main.activeTab && tab.kind === 'browser')
      if (url && target.reuse && current) {
        workspace.show('main')
        void browserNative(current.id, 'navigate', { url }).catch(() => { workspace.openBrowserTab('browser', url, title) })
        return
      }
      if (!url) {
        const found = current ?? main?.tabs.find(tab => tab.kind === 'browser')
        if (found) { workspace.setLayout('browser'); workspace.activate('main', found.id); return }
      }
      if (!workspace.openBrowserTab('browser', url, title)) result = { ok: false, reason: t('当前窗口太小，无法分屏') }
    })
    return result
  }
  const panes = Object.keys(workspace.state.panes)
  // 1) 还没有分屏：直接建一块（容量检查在 add 里，放不下就返回原因，不假装成功）。
  if (!panes.length) {
    const created = workspace.add('browser', url, title)
    return created ? { ok: true, reason: '' } : { ok: false, reason: t('当前窗口太小，无法分屏') }
  }
  workspace.state.hidden = false
  const existing = workspace.tabs.value.find(entry => entry.tab.kind === 'browser')
  // 2) 已经有浏览器屏：激活它，不重复建；带链接时按「当前页 / 新标签」分流。
  if (existing) {
    workspace.activate(existing.pane, existing.tab.id)
    if (!url) return { ok: true, reason: '' }
    if (target.reuse) {
      // user:“命令面板：在当前页打开链接”+(先按当前页导航；原生 webview 还没创建时退回开新标签)。
      void browserNative(existing.tab.id, 'navigate', { url }).catch(() => { workspace.add('browser', url, title, existing.pane) })
      return { ok: true, reason: '' }
    }
    const opened = workspace.add('browser', url, title, existing.pane)
    return opened ? { ok: true, reason: '' } : { ok: false, reason: t('当前窗口太小，无法分屏') }
  }
  // 3) 有分屏但没有浏览器标签：在当前这块屏里开一个。
  const pane = workspace.state.panes[workspace.state.activePane] ? workspace.state.activePane : panes[0]
  const opened = workspace.add('browser', url, title, pane)
  return opened ? { ok: true, reason: '' } : { ok: false, reason: t('当前窗口太小，无法分屏') }
}
/** 当前屏的活动标签：入口与快捷键都按“眼前这一块”判断，不猜用户想切哪一块屏。 */
function activeSplitTab(): { pane: string; tab: SplitTab } | null {
  const pane = workspace.state.panes[workspace.state.activePane]
  const tab = pane?.tabs.find(item => item.id === pane.activeTab)
  return tab && pane ? { pane: pane.id, tab } : null
}
// user:“悬浮窗的全局入口（现在只能从某个浏览器标签的工具栏进）”+
// (竖栏与命令面板共用：先确保有一块浏览器标签，再把它切成悬浮——点一下就看见浮窗，不用先找菜单)。
function openBrowserFloatFromRail(): void {
  const result = openBrowserTarget({ url: '' })
  if (!result.ok) { showToast('notice', result.reason, 5000); return }
  const active = activeSplitTab()
  if (active?.tab.kind === 'browser') workspace.setSurfaceMode(active.tab.id, 'float')
}
// user:“聚焦是一个无意义功能，移除”+(快捷键在分屏和浮层之间切换，沿用真实的工作区落点)。
function cycleActiveSurface(): void {
  const float = workspace.floats.value.find(entry => entry.tab.id === workspace.floatFocus.value)
  if (float?.tab.kind === 'browser') { workspace.pinCommit(float.tab.id); return }
  const active = activeSplitTab()
  if (active?.tab.kind === 'browser') workspace.setSurfaceMode(active.tab.id, 'float')
}
function openBrowserFromRail(): void {
  changeDesktopWorkspace('browser', () => {
    const result = openBrowserTarget({ url: '' })
    if (!result.ok) showToast('notice', result.reason, 5000)
  })
}
// user:“命令面板：在当前页打开链接”+(面板不弹输入框：读剪贴板里的链接，落在当前这块浏览器屏)。
async function openLinkFromClipboard(): Promise<void> {
  let text = ''
  try {
    text = await navigator.clipboard.readText()
  } catch {
    showToast('notice', t('无法读取剪贴板，请先复制一个链接'), 5000)
    return
  }
  const result = openLinkInCurrentPage(text)
  if (!result.ok) showToast('notice', result.reason, 5000)
}

// 侧栏顶部的模式下拉（Codex 里产品名的位置）：Agent / Study / Workflow。
// 菜单锚在触发按钮下方（不跟鼠标点走），每项带一句小字说明。
const MODE_DESCRIPTIONS: Record<string, string> = {
  get agent() { return t("处理您的日常任务") },
  get study() { return t("学习、探索、温习") },
  get workflow() { return t("构建稳定的工作流程") },
}
function openModeMenu(event: MouseEvent): void {
  const trigger = event.currentTarget instanceof HTMLElement ? event.currentTarget : null
  const rect = trigger?.getBoundingClientRect()
  const modes = appModes.value
  openContextMenu({
    event,
    anchor: rect
      ? { type: 'point', x: rect.left, y: rect.bottom + 6 }
      : undefined,
    items: modes.map((mode) => {
      const key = `${mode.pluginId}:${mode.id}`
      return {
        id: `mode-${key}`,
        label: mode.title,
        description: MODE_DESCRIPTIONS[mode.id],
        checked: key === activeAppModeKey.value,
        attributes: { 'data-sidebar-mode-option': key },
        action: () => selectAppModeByKey(key),
      }
    }),
    ownerId: 'sidebar-mode-switcher',
    ariaLabel: '切换模式',
  })
}
// Ctrl+K 全局搜索：与侧边栏「搜索」按钮一样切 showSearch（同一 SearchShell 入口）。
// 打开时避免触发浏览器/输入框插件快捷键（旧 SessionSearchDialog 已并入 SearchShell）。
// Ctrl+N / Ctrl+O / Ctrl+B / Ctrl+J 是搜索弹窗里列出的那四条，标签写出来了就得真的能按。
function isTextEntryTarget(target: EventTarget | null): boolean {
  const element = target as HTMLElement | null
  if (!element) return false
  const tag = element.tagName
  return tag === 'INPUT' || tag === 'TEXTAREA' || element.isContentEditable === true
}

function handleGlobalSearchKeydown(event: KeyboardEvent): void {
  // user:“开局的引导体验极差且有bug”+(配置表单打开时，工作台快捷键不跳转到其它页面。)
  if (showOnboarding.value || firstRunSetupVisible.value) return
  if (!(event.ctrlKey || event.metaKey)) return
  const key = event.key.toLowerCase()
  if (key === 'k') {
    event.preventDefault()
    openSearch()
    return
  }
  // user:“快捷键 Ctrl+Shift+B”+(竖栏那枚浏览器图标与这个快捷键走同一个入口，行为一致)。
  if (key === 'b' && event.shiftKey) {
    event.preventDefault()
    openBrowserFromRail()
    return
  }
  // The rest are document-level actions; inside a text field the browser's own
  // editing keys must win.
  if (isTextEntryTarget(event.target)) return
  // user:“补一个全局切换（例如 Ctrl+Shift+M 循环三态）”+
  // (文档级动作放在输入框判断之后：正在打字时让位给网页/输入法自己的按键)。
  if (key === 'm' && event.shiftKey) {
    event.preventDefault()
    cycleActiveSurface()
    return
  }
  if (key === 'n') {
    event.preventDefault()
    void createStartPageSession()
    return
  }
  if (key === 'o') {
    event.preventDefault()
    showProjectPicker.value = true
    return
  }
  if (key === 'b') {
    event.preventDefault()
    toggleProjectSidebar()
    return
  }

}
const showOnboarding = ref(false)
// Rust 监视线程发现后端进程退出时置位，顶部横幅提示（audit 20 S3）。
const backendCrashed = ref(false)
const lastEvent = workbench.lastEvent
const pluginModeRuntime = createPluginModeRuntime()
const pluginModes = ref<PluginMode[]>([])
const coreAppMode = {
  pluginId: 'core',
  id: 'agent',
  title: 'Agent',
  entry: '',
  icon: 'agent',
  enabled: true,
  load: async () => ({}) as never,
} as PluginMode
const appModes = computed<PluginMode[]>(() => [coreAppMode, ...pluginModes.value])
const mobileModeOptions = computed(() => appModes.value.map((mode) => ({
  id: mode.pluginId + ':' + mode.id,
  label: mode.title,
})))
const activeAppModeKey = ref('core:agent')
const activeMobileModeId = computed(() => activeAppModeKey.value)
const activeAppMode = computed(() => (
  appModes.value.find((mode) => mode.pluginId + ':' + mode.id === activeAppModeKey.value)
    || coreAppMode
))
const activePluginMode = computed(() => (
  activeAppMode.value.pluginId === 'core' ? null : activeAppMode.value
))
const activePluginSurface = computed<PluginModeSurface | undefined>(() => {
  const mode = activePluginMode.value
  return mode ? pluginModeRuntime.get(mode.pluginId + ':' + mode.id) : undefined
})
const pluginUsesCoreThread = computed(() => (
  Boolean(activePluginMode.value)
  && readPluginSurface(activePluginSurface.value?.useCoreThread, false)
))
const activePluginSidebarContributions = computed(() => (
  readPluginSurface(activePluginSurface.value?.rightSidebar, [])
))
const nextAppModeTitle = computed(() => {
  const modes = appModes.value
  if (modes.length < 2) return t("没有可切换的插件模式")
  const index = modes.findIndex((mode) => mode.pluginId + ':' + mode.id === activeAppModeKey.value)
  return t("切换到 ") + (modes[(index + 1) % modes.length]?.title || t("下一个模式"))
})

function modeKey(mode: PluginMode): string {
  return mode.pluginId + ':' + mode.id
}

function isActivePluginSession(): boolean {
  return isPluginOwnedSession(sessions.value.find((session) => session.id === activeSessionId.value))
}

/**
 * Composer takeover — waiting approvals/questions.
 *
 * While the runtime waits for the user, anything typed into the composer is
 * queued as ordinary turn input (the thread status is `waiting`, so the submit
 * path queues instead of starting a turn) and never answers the request. The
 * composer input area is therefore replaced by the decision panel, which sends
 * its choices through the one existing approval channel.
 */
const pendingDecisions = computed(() => {
  if (activePluginMode.value) return []
  const pool = workbench.snapshot.value?.core?.decisions
    ?? workbench.snapshot.value?.core?.interactions
  // One display authority: the interaction pool. It gains a row when a card
  // appears, keeps its assigned sequence through processing, and drops the row
  // the moment the answer is durable — the next card then takes the slot. A
  // message-tree card is used only when the snapshot carries no pool at all.
  return selectVisiblePendingDecisions(
    workbench.messages.value,
    pool,
    {
      submittingRequestIds: workbench.approval.submittingRequestIds.value,
      requests: workbench.snapshot.value?.core?.requests,
    },
  )
})
// user:“Approval 维持原有行为：仍然将输入栏变形为审批卡；Question 不接管输入栏”
// +(只有审批会顶掉输入栏；有待处理提问时输入栏照常可用，只用占位文字提示。)
const approvalDecisions = computed(() =>
  pendingDecisions.value.filter(item => !item.isQuestion),
)
const pendingQuestions = computed(() =>
  pendingDecisions.value.filter(item => item.isQuestion),
)
const composerTakenOver = computed(() => !isProtagonistSession(activeSessionId.value || '') && approvalDecisions.value.length > 0)
const composerPlaceholder = computed(() => (
  activePluginMode.value
    ? readPluginSurface(activePluginSurface.value?.composerPlaceholder, t("输入内容…"))
    : pendingQuestions.value.length > 0
      ? t("有提问待处理")
      : isProtagonistSession(activeSessionId.value || '')
        ? t("给 Sunday 发消息...")
        : t("给 Sunday 发送任务...")
))
const approvalChannelReady = computed(() => workbench.connectionState.value === 'open')

const composerInputDisabled = computed(() => {
  if (activePluginMode.value) {
    return readPluginSurface(activePluginSurface.value?.composerDisabled, true)
  }
  return false
})

// user:“本地轻量语音识别功能”+(桌面 Windows 听写只写草稿，不在后台、切换会话或接管输入栏后继续采集)。
const dictationAvailable = computed(() => appRuntime.platform === 'desktop' && appRuntime.capabilities.desktopWindow
  && /Windows/i.test(navigator.userAgent) && !shouldHideComposer.value && !activePluginMode.value
  && !composerTakenOver.value && !composerInputDisabled.value)

// user:“把语音能力加进每一个会话中”+(历史、空会话和项目切换必须明确区分，不让迟到的本机识别/音频越界)。
const chatVoiceScope = computed(() => JSON.stringify([activeSessionId.value, activeProjectId.value, selectedProjectId.value]))

const composerSendDisabled = computed(() => {
  if (dictating.value) return true
  if (activePluginMode.value) {
    const attachmentOnly = readPluginSurface(activePluginSurface.value?.allowAttachmentOnlySubmit, false)
    return composerInputDisabled.value || (!composerText.value.trim() && !(attachmentOnly && pendingAttachments.value.length))
  }
  // A pending decision owns the input area: sending a queued draft from here
  // would look like an answer without answering anything.
  if (composerTakenOver.value) return true
  return composerInputDisabled.value
    || liveComposerController.submitting.value
    || hasBlockingFailure.value
    || !activeSessionId.value
    || (!composerText.value.trim() && pendingAttachments.value.length === 0)
})


// 右侧栏悬停卡正占着区域：壳层据此在指针移向卡片时不收竖栏。

// 从方案发起任务：待选项目；选定后预制提示词而不是直接发送。
const pendingPlanLaunch = ref<(PlanLaunchSource & { action: PlanLaunchAction }) | null>(null)

/**
 * "开工"（资料库）：方案即「方案/」文件夹里的一篇文档。点下开工先不干活——
 * 弹卡片问清楚在哪个项目里开工；选完把执行提示词预制进输入框，发不发、
 * 什么时候发由用户自己按。
 */
function startPlanFromLibrary(source: PlanLaunchSource): void {
  pendingPlanLaunch.value = { ...source, action: 'start' }
}

/** 方案动作（讨论 / 审查 / 修订 / 实施 / 检查落实情况）：同样先选项目，
 *  再给这份方案开一个专属会话并预制带上下文的提示词。 */
function startPlanActionFromLibrary(payload: PlanLaunchSource & { action: PlanAction }): void {
  pendingPlanLaunch.value = payload
}

let openingNoteAgent = false
// user:“快捷跳转agent，并将此笔记在右侧作为分屏”+(保留会话草稿，准备带笔记定位的任务并交还发送权)。
async function openLibraryNoteAgent(note: NoteAgentLaunch): Promise<void> {
  if (openingNoteAgent) return
  openingNoteAgent = true
  try {
    if (activeAppModeKey.value !== 'core:agent') await switchModeSession('core:agent')
    if (!activeSessionId.value) await createStartPageSession()
    if (!activeSessionId.value) {
      showToast('error', t('先打开一个 Agent 会话'))
      return
    }
    workspace.setLayout('agent')
    closeFullArea()
    if (!openAgentNotePreview(workspace, note)) showToast('error', t('当前窗口放不下笔记分屏'))
    composerText.value = [composerText.value.trimEnd(), noteAgentDraft(note)].filter(Boolean).join('\n\n')
    void nextTick(resizeComposerTextarea)
    focusComposer(composerText.value.length)
  } catch (error) {
    showToast('error', messageFromError(error))
  } finally {
    openingNoteAgent = false
  }
}

/** 选定项目后：切到该项目、新建会话，预制对应动作的提示词，并把方案与会话
 *  关联起来（frontmatter 的 关联: 会话:<id>），不要求用户学习额外流程。 */
async function confirmPlanLaunchProject(projectId: string): Promise<void> {
  const launch = pendingPlanLaunch.value
  pendingPlanLaunch.value = null
  if (!launch) return
  // user:“全修，但是不要过度工程化”+(会话关联和方案路径都使用发起动作时记录的源项目)。
  const { entry: plan, sourceProjectId } = launch
  const project = projects.value.find((item) => item.id === projectId)
  if (!project) return
  selectedProjectId.value = project.id
  rememberRecentProject(project)
  try {
    await projectWorkspace.createProjectSession(project.id)
  } catch (error) {
    showToast('error', messageFromError(error), 6000)
    return
  }
  // 方案与这次会话建立联系：下次在新会话也能顺着它继续（PRD §9.1）。
  const linkedSessionId = activeSessionId.value
  if (linkedSessionId && plan.path) {
    void projectClient.setPlanLibraryMeta(sourceProjectId, plan.path, {
      related_sessions: [linkedSessionId],
    }).catch(() => undefined)
  }
  closeFullArea()
  const rootSource = projects.value.find((item) => item.id === sourceProjectId)
  const sameProject = sourceProjectId === projectId
  composerText.value = buildPlanLaunchPrompt(launch.action, plan, {
    sameProject,
    projectName: rootSource?.name || sourceProjectId,
    absolutePath: sameProject ? plan.path : absoluteArtifactPath({ path: plan.path, uri: '' }, rootSource?.workRoot),
  })
  void nextTick(resizeComposerTextarea)
  focusComposer(composerText.value.length)
}

/** 资料库「导入」：桌面给源文件路径，其它环境给文件名与正文；取消返回 null。 */
async function pickPlanImportFile(): Promise<{ path?: string; name?: string; text?: string } | null> {
  const picker = appRuntime.capabilities.files
  if (!picker) return null
  const peer = appRuntime.capabilities.remote?.peer || ''
  const current = () => {
    if ((appRuntime.capabilities.remote?.peer || '') !== peer)
      throw new Error('所选设备已更换；没有导入文件')
  }
  if (picker.pickPaths) {
    const paths = await picker.pickPaths({ multiple: false, accept: '.md,text/markdown' })
    const path = paths?.[0]
    if (!path) return null
    current()
    if (!isLocalPickedPath(path)) return { path }
    const file = await localPickedFile(path, undefined, 2_000_000)
    const text = await file.text()
    current()
    return { name: file.name, text }
  }
  if (!picker.pick) return null
  const files = await picker.pick({ multiple: false, accept: '.md,text/markdown' })
  const file = files?.[0]
  if (!file) return null
  const text = await file.text()
  current()
  return { name: file.name, text }
}

/**
 * 资料库的上传：选文件 → 落到项目「资料/」并登记成一份输入成果。
 *
 * 复用与会话附件同一条字节通路（手工 multipart），所以桌面与手机走的是同一形状。
 */
async function uploadArtifactFiles(folder: string): Promise<void> {
  const projectId = activeProjectId.value
  if (!projectId) throw new Error(t("先在左侧选择一个项目"))
  const picker = appRuntime.capabilities.files
  if (!picker) throw new Error(t("当前环境不支持文件选择"))
  const peer = appRuntime.capabilities.remote?.peer || ''
  const selection = picker.pickPathBatch ? await picker.pickPathBatch({ source: 'file', multiple: true }) : null
  const files = selection?.files ?? await picker.pick?.({ source: 'file', multiple: true })
  const failures: string[] = selection?.failed.map(item => item.name + '：' + item.reason) ?? []
  if (activeProjectId.value !== projectId || (appRuntime.capabilities.remote?.peer || '') !== peer)
    throw new Error('项目或设备已切换；所选文件没有上传')
  const folderQuery = folder ? '?folder=' + encodeURIComponent(folder) : ''
  const target = '/projects/' + encodeURIComponent(projectId) + '/artifacts' + folderQuery
  for (const item of files ?? []) {
    const read = item as File & { path?: string }
    try {
      const file = read.path ? await localPickedFile(read.path, read.name, (peer ? 46 : 50) * 1024 ** 2) : read
      const multipart = await encodeMultipartFile(file)
      const response = peer ? await postFileMultipart(peer, target, multipart) : await postLocalFile(target, multipart)
      if (response.status < 200 || response.status >= 300)
        throw new Error(new TextDecoder().decode(response.body) || 'HTTP ' + response.status)
    } catch (error) {
      failures.push(item.name + '：' + (error instanceof Error ? error.message : String(error)))
    }
  }
  if (failures.length) throw new Error(t("上传失败 {0} 个 — {1}", { 0: failures.length, 1: failures[0] }))
}

const uiPreferences = useCoreUiPreferences('lamtools.core.ui.preferences')
const { density, contentWidth, theme, themeMode, themeSchedule, effectiveThemeMode } = uiPreferences
const availableModels = ref<RawModel[]>([])
const availableProviders = ref<RawProvider[]>([])
const modelGroups = ref<RawModelGroup[]>([])
const modelGroupsRevision = ref<number | undefined>(undefined)
const modelCatalogView = ref<CoreModelCatalogView>('provider')
const defaultModelId = ref('')

// user:“开局的引导体验极差且有bug”+(完成配置这一步需要一个可选的聊天模型和它所属服务的密钥。)
// An already configured desktop-local model does not require a cloud key.
const configuredChatModels = computed(() => availableModels.value.filter(model =>
  !model.catalog_alias_of && model.enabled !== false && (!model.capability || model.capability === 'text' || model.capability === 'multimodal')
  && availableProviders.value.some(provider => provider.id === model.provider_id && credentialsConfigured(provider)),
))
const hasConfiguredProvider = computed(() => configuredChatModels.value.length > 0)

// user:“dev 界面一直卡在加载中”+(coreSessions 必须在使用之前声明：下面的开工清单计算属性在 setup 期
// 就会被求值，声明放到后面会触发 TDZ「Cannot access coreSessions before initialization」，
// 结果是 setup 抛错、应用从未挂载、启动画面永不消失)。
const coreSessions = computed(() => sessions.value.filter((session) => !isInternalSession(session)))

// --- 开工清单 -------------------------------------------------------------
// user:“配置好你的 API key ，新建第一个项目与会话，发送第一条消息，就完事了”
// +(不讲课：清单只认三件真实结果，三格打完自己收起来)。
const firstRunMemoryState = ref(readFirstRunMemory())
const firstRunClosed = ref(isFirstRunClosed(firstRunMemoryState.value))
const firstRunEligible = ref(false)
// user:“首屏配置，左白色背景‘直接开始’，右黑色背景白色控件多步”+(首次启动先走配置，完成后才显示项目与会话提示。)
const firstRunSetupVisible = computed(() => firstRunEligible.value && !firstRunClosed.value
  && (!firstRunMemoryState.value.setupCompleted || !hasConfiguredProvider.value))
function firstRunDismiss(): void {
  firstRunMemoryState.value = writeFirstRunMemory({ dismissed: true })
  firstRunClosed.value = true
}

const permissionMode = ref<'read_only' | 'limited_edit' | 'full_edit'>('full_edit')
const defaultPermissionPreset = ref<CorePermissionPreset>('auto')
const allowAccessOutsideWorkdir = ref(false)
/**
 * 每块启动数据是否真的读到过。
 *
 * user:“类似的时序问题不要再犯，检查”+(「读到空」和「还没读到」以前是同一副面孔，
 * 于是一次时序失败看起来就像数据被人删了：界面写着「暂无可用模型」「还没有项目」。
 * 这里按块记账，没读到的交给后台补齐计划继续补，读到了才允许显示空状态)。
 */
const startupLoad = ref({
  projects: false,
  sessions: false,
  models: false,
  modelGroups: false,
  permission: false,
  pluginModes: false,
})
// user:“开局的引导体验极差且有bug”+(首次引导留在输入框上方，启动时只判定一次，建好会话后继续到发消息。)
watch(() => appRuntime.platform === 'desktop' && startupLoad.value.projects && startupLoad.value.sessions && startupLoad.value.models, (ready) => {
  if (!ready) return
  firstRunEligible.value = firstRunVisibleAfterStartup(
    startupLoad.value, coreSessions.value.length > 0, firstRunMemoryState.value,
  )
  if (firstRunEligible.value && !firstRunMemoryState.value.started) {
    firstRunMemoryState.value = writeFirstRunMemory({ started: true })
  }
}, { once: true })
/** 模型还没读到过：菜单该说「正在加载」，而不是断言「暂无」。 */
const modelsPending = computed(() => !startupLoad.value.models)
const { pendingAttachments, attachmentInputItems, hasBlockingFailure, hasAttachment, addProcessing, addUploaded, markFailed, removeAttachment, removeSubmittedAttachments, discardSession: discardAttachmentSession, dispose: disposeAttachmentSessions, setSession: setAttachmentSession } = usePendingAttachments()
// File bytes and native path handles stay in memory, scoped to their original chat.
const failedReferenceSources = new Map<string, Map<string, File | { path: string; name: string }>>()
function rememberFailedReference(sessionId: string, path: string, source: File | { path: string; name: string }) {
  const sources = failedReferenceSources.get(sessionId) || new Map()
  sources.set(path, source)
  failedReferenceSources.set(sessionId, sources)
}
function forgetFailedReference(sessionId: string, path: string) {
  const sources = failedReferenceSources.get(sessionId)
  sources?.delete(path)
  if (sources?.size === 0) failedReferenceSources.delete(sessionId)
}
function discardComposerAttachments(sessionId: string) {
  failedReferenceSources.delete(sessionId)
  discardAttachmentSession(sessionId)
  clearComposerDraft(resolveComposerDraftStorage(), sessionId)
}
onBeforeUnmount(() => { failedReferenceSources.clear(); disposeAttachmentSessions() })
watch(attachmentInputItems, (items) => {
  workbench.attachments.value = items
}, { immediate: true })
// user:“我怀疑点击附件或者@link 后会出现样式错位的 bug”+(引用是程序插进编辑器的，
// 不走输入事件；高度不重量就会停在旧值，看起来就是整块错位)。
watch(pendingAttachments, () => { void nextTick(resizeComposerTextarea) }, { deep: true })
// user:“输入信息包含待发附件，按会话保存且重启恢复”+(托盘本身在组合式里按会话
// 落 localStorage；这里只负责把可发送的附件同步给 workbench)。
// The attachment array in the workbench is only the sendable projection.
// Empty does not mean the tray is empty (uploading/failed files are excluded).
// Accepted submissions already remove their own confirmed IDs via the callback.
watch(composerText, text => {
  const paths = new Set(referenceSpans(text).map(s => s.path))
  for (const item of pendingAttachments.value) {
    if (item.path && !paths.has(item.path.replace(/\\/g, '/'))) {
      if (activeSessionId.value) forgetFailedReference(activeSessionId.value, item.path)
      removeAttachment(item.id)
    }
  }
})
function handleNativeAttachmentDrop(event: Event) {
  const paths = (event as CustomEvent<string[]>).detail
  if (!paths?.length) return
  const files = paths.map(path => ({ path, name: path.split(/[\\/]/).pop() || path }))
  if (!auxiliaryWorkspace.routeAttachmentDrop(files)) void uploadFiles(files)
}
window.addEventListener('lamtools:drop-files', handleNativeAttachmentDrop)
onBeforeUnmount(() => window.removeEventListener('lamtools:drop-files', handleNativeAttachmentDrop))
const threadScrollEl = ref<HTMLElement | null>(null)
const threadBottomSentinel = ref<HTMLElement | null>(null)
const outlineNavigator = ref<{ updateScroll: () => void } | null>(null)
const latestActivityIndicator = ref<HTMLElement | null>(null)
const historyCapEl = ref<HTMLElement | null>(null)
const threadScroll = useCoreAutoFollowScroll(threadScrollEl, { sentinelRef: threadBottomSentinel })
const historyPageLoading = ref(false)
const historyPageNetworkLoading = ref(false)
const COMPOSER_MAX_ROWS = 5
let latestActivityMotion: gsap.MatchMedia | null = null
let latestActivityTween: gsap.core.Tween | null = null
let historyScrollCeiling: number | null = null
let restoringHistoryAnchor = false

function historyCapReducedMotion(): boolean {
  return typeof window !== 'undefined'
    && typeof window.matchMedia === 'function'
    && window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

function cancelHistoryCapMotion(element?: Element): void {
  const target = element instanceof HTMLElement ? element : historyCapEl.value
  if (target) gsap.killTweensOf(target)
}

function enterHistoryCap(element: Element, done: () => void): void {
  const target = element as HTMLElement
  cancelHistoryCapMotion(target)
  if (historyCapReducedMotion()) {
    gsap.set(target, { autoAlpha: 1, y: 0 })
    done()
    return
  }
  gsap.fromTo(
    target,
    { autoAlpha: 0, y: -6 },
    { autoAlpha: 1, y: 0, duration: 0.18, ease: 'power2.out', onComplete: done },
  )
}

function leaveHistoryCap(element: Element, done: () => void): void {
  const target = element as HTMLElement
  cancelHistoryCapMotion(target)
  if (historyCapReducedMotion()) {
    gsap.set(target, { autoAlpha: 0, y: 0 })
    done()
    return
  }
  gsap.to(target, {
    autoAlpha: 0,
    y: -4,
    duration: 0.12,
    ease: 'power1.in',
    onComplete: done,
  })
}

interface ThreadHistoryAnchor {
  element: HTMLElement
  viewportOffset: number
}

function captureThreadHistoryAnchor(el: HTMLElement): ThreadHistoryAnchor | null {
  const viewportTop = el.getBoundingClientRect().top
  const candidates = Array.from(el.querySelectorAll<HTMLElement>('[data-message-id]'))
  const element = candidates.find(candidate => candidate.getBoundingClientRect().bottom >= viewportTop)
  if (!element) return null
  return {
    element,
    viewportOffset: element.getBoundingClientRect().top - viewportTop,
  }
}

function restoreThreadHistoryAnchor(el: HTMLElement, anchor: ThreadHistoryAnchor | null): boolean {
  if (!anchor || !anchor.element.isConnected || !el.contains(anchor.element)) return false
  const currentOffset = anchor.element.getBoundingClientRect().top - el.getBoundingClientRect().top
  const delta = currentOffset - anchor.viewportOffset
  if (Math.abs(delta) >= 0.5) el.scrollTop += delta
  return true
}

function afterHistoryLayoutFrame(): Promise<void> {
  if (typeof requestAnimationFrame !== 'function') return Promise.resolve()
  return new Promise(resolve => requestAnimationFrame(() => resolve()))
}

async function loadEarlierMessages(): Promise<void> {
  if (historyPageLoading.value || !hasMoreHistory.value) return
  const sessionId = activeSessionId.value
  if (!sessionId) return
  const el = threadScrollEl.value
  const prevScrollTop = el?.scrollTop ?? 0
  const prevHeight = el?.scrollHeight ?? 0
  const anchor = el ? captureThreadHistoryAnchor(el) : null
  historyScrollCeiling = el?.scrollTop ?? null
  historyPageLoading.value = true
  historyPageNetworkLoading.value = !historyBuffered.value
  try {
    await loadMoreHistory()
    await nextTick()
    if (activeSessionId.value !== sessionId) return
    // Preserve the first visible message at its exact viewport coordinate.
    // Unlike scrollHeight deltas this remains stable with content-visibility
    // estimates and variable-height process cards.
    if (el && el === threadScrollEl.value) {
      restoringHistoryAnchor = true
      try {
        if (!restoreThreadHistoryAnchor(el, anchor) && el.scrollHeight > prevHeight) {
          el.scrollTop = prevScrollTop + (el.scrollHeight - prevHeight)
        }
        historyScrollCeiling = el.scrollTop
        await afterHistoryLayoutFrame()
        restoreThreadHistoryAnchor(el, anchor)
        historyScrollCeiling = el.scrollTop
        threadScroll.handleScroll()
        outlineNavigator.value?.updateScroll()
      } finally {
        restoringHistoryAnchor = false
      }
    }
  } finally {
    historyScrollCeiling = null
    restoringHistoryAnchor = false
    historyPageLoading.value = false
    historyPageNetworkLoading.value = false
  }
}

function handleThreadWheel(event: WheelEvent): void {
  threadScroll.handleWheel(event)
  if (historyPageLoading.value && historyScrollCeiling !== null && event.deltaY < 0) {
    event.preventDefault()
  }
}

function handleThreadScroll(): void {
  const el = threadScrollEl.value
  if (el && !restoringHistoryAnchor) {
    const cappedScrollTop = coreApplyHistoryScrollCeiling(
      el.scrollTop,
      historyScrollCeiling,
      historyPageLoading.value,
    )
    if (cappedScrollTop !== el.scrollTop) {
      el.scrollTop = cappedScrollTop
      outlineNavigator.value?.updateScroll()
      return
    }
  }
  threadScroll.handleScroll()
  // Share the existing passive thread scroll channel with the outline rail;
  // the navigator coalesces geometry work into one animation frame.
  outlineNavigator.value?.updateScroll()
  if (!el || !coreShouldAutoLoadHistory(
    el.scrollTop,
    hasMoreHistory.value,
    historyPageLoading.value,
    coreHistoryAutoLoadThreshold(el.clientHeight),
  )) return
  void loadEarlierMessages().catch(error => setLoadError(messageFromError(error)))
}

const defaultModel = computed(() => (
  availableModels.value.find((model) => model.id === defaultModelId.value) || null
))
const executionControls = useCoreExecutionControlsState({
  models: availableModels,
  providers: availableProviders,
  groups: modelGroups,
  catalogView: modelCatalogView,
  defaultModel,
  storage: window.localStorage,
  initial: { thinkingMode: 'high', permissionPreset: defaultPermissionPreset.value },
  onControlsChanged: persistSessionComposerControls,
  onModelAutoReplaced: (fromModelId: string, toModelId: string) => {
    const label = (id: string) => {
      const model = availableModels.value.find((item) => item.id === id)
      return String(model?.display_name || model?.model_id || id || '')
    }
    showToast('notice', t("原模型「{0}」已不可用，已改用「{1}」", { 0: label(fromModelId), 1: label(toModelId) }), 8000)
  },
})
const {
  modelOptions,
  selectedModelId,
  selectedThinkingMode,
  shallowThinkingEnabled,
  thinkingModeOptions,
  activeMode,
  permissionPreset,
  selectMode,
} = executionControls
const realtimeFooterTarget = ref<HTMLElement | null>(null)
function realtimeCatalog(view: 'group' | 'provider') {
  return coreModelSelectOptions({models: availableModels.value, providers: availableProviders.value, groups: modelGroups.value, view})
}

const modeOptions = computed(() =>
  activePluginMode.value ? [] : [
    { value: 'chat', get label() { return t("聊天") } },
    { value: 'work', get label() { return t("工作") } },
  ]
)
const assistantModelLabels = computed<Record<string, string>>(() => {
  const labels: Record<string, string> = {}
  for (const model of availableModels.value) {
    const label = String(model.display_name || model.model_id || model.id || '').trim().toUpperCase()
    if (!label) continue
    for (const modelId of [model.id, model.model_id]) {
      if (modelId) labels[modelId] = label
    }
  }
  return labels
})
const runtimeModeLabel = computed(() => (
  activePluginMode.value?.title
    || modeOptions.value.find((option) => option.value === activeMode.value)?.label
    || activeMode.value
    || t("模式")
))

const latestStatus = workbench.turnState
const activeTurnId = workbench.activeTurnId
// 会话活动的唯一派生源：mainRunning = 主代理在工作（状态 a）；
// awaitingSubAgents = 主代理已结束、但本会话派出的子代理仍在运行（状态 b）。
// 所有"忙碌/禁用"判断都读这两个值，不再各处直接看 status。
const sessionActivity = workbench.sessionActivity
const effectiveSubAgentRecords = computed(() => sessionActivity.value.memberStatusRecords)
const activeTurnRunning = computed(() => sessionActivity.value.mainRunning)
const awaitingSubAgents = computed(() => sessionActivity.value.awaitingSubAgents)
const pendingSubAgentNames = computed(() => sessionActivity.value.pendingSubAgentNames)
// 成员在跑只改停止按钮的说明文案，绝不把这一格改成发送或取消：只要服务端说这一轮
// 还在跑，停止就必须一直可用。
const composerStopTitle = computed(() => (
  awaitingSubAgents.value ? t("停止运行（子代理仍在运行）") : t("停止运行")
))

// 助手刚写完方案时，打开着的资料库自动刷新列表（回合收束即为信号）。
watch(activeTurnRunning, (running, previous) => {
  // user:“库 全部都变成browser统一为browser的标签页”+(常驻的资料库标签也收到任务完成后的刷新信号)。
  if (!running && previous) libraryRefreshTick.value += 1
})
const rollbackActiveTurn = computed(() => ['running', 'waiting'].includes(latestStatus.value))

/** 应用内确认框：标题 + 一行对象名 + 取消/确认，替代系统弹窗。 */
type AppConfirmRequest = {
  confirmLabel?: string
  title: string
  detail?: string
  action: () => void | Promise<void>
}
const appConfirm = ref<AppConfirmRequest | null>(null)

function askConfirm(request: AppConfirmRequest): void {
  appConfirm.value = request
}

async function confirmAppAction(): Promise<void> {
  const request = appConfirm.value
  appConfirm.value = null
  if (request) await request.action()
}

/** 长按终止：先确认，并列出这次终止会丢弃什么。 */
function requestComposerTerminate(): void {
  if (!(composerActionMode.value === 'stop' || composerActionMode.value === 'resume')) return
  appConfirm.value = {
    title: t("终止这个回合？"),
    detail: terminateDiscardSummary(),
    confirmLabel: t("终止"),
    action: () => { void liveComposerController.terminate() },
  }
}

/** 终止会丢弃什么：未完成的步骤与未回答的子代理提问，已完成的工具结果保留。 */
function terminateDiscardSummary(): string {
  const pending = pendingDecisions.value.length
  const members = sessionActivity.value.interruptibleSubAgentNames.length
    + sessionActivity.value.resumableSubAgentNames.length
  const parts: string[] = []
  if (members > 0) parts.push(t("正在运行或已暂停的子代理 {count} 个", { count: members }))
  if (pending > 0) parts.push(t("未回答的子代理提问 {count} 个", { count: pending }))
  parts.push(t("未完成的步骤"))
  return t("将丢弃：{items}。已完成的工具结果会保留，终止后不能继续。", { items: parts.join('、') })
}

function stopLatestActivityMotion(): void {
  latestActivityTween?.kill()
  latestActivityTween = null
  latestActivityMotion?.revert()
  latestActivityMotion = null
  if (latestActivityIndicator.value) {
    gsap.set(latestActivityIndicator.value, { clearProps: 'transform' })
  }
}

function syncLatestActivityMotion(): void {
  stopLatestActivityMotion()
  if (!activeTurnRunning.value) return

  void nextTick(() => {
    const target = latestActivityIndicator.value
    if (!target || !activeTurnRunning.value) return

    latestActivityMotion = gsap.matchMedia()
    latestActivityMotion.add('(prefers-reduced-motion: no-preference)', () => {
      latestActivityTween = gsap.to(target, {
        rotation: 360,
        transformOrigin: '50% 50%',
        duration: 0.9,
        ease: 'none',
        repeat: -1,
      })
      return () => {
        latestActivityTween?.kill()
        latestActivityTween = null
      }
    })
  })
}

watch([activeTurnRunning, latestActivityIndicator], syncLatestActivityMotion, { flush: 'post' })

const protagonistSession = computed(() => coreSessions.value.find(s => isProtagonistSession(s.id)))
const ordinaryProjects = computed(() => projects.value.filter(p => !isProtagonistProject(p.id)))
const coreProjectGroups = computed(() => buildCoreProjectGroups(ordinaryProjects.value, coreSessions.value.filter(s => !isProtagonistSession(s.id))))
// user:手机端和桌面端的会话和项目排序同步（访问时）
const sidebarOrderSync = useSidebarOrderSync(appRuntime.requestRpc, coreProjectGroups, appRuntime.platform === 'desktop')
const sharedSidebarOrder = sidebarOrderSync.order
const mobileOrderedProjectGroups = computed(() => {
  const order = sharedSidebarOrder.value || {}
  const pinned = new Set(order.pinnedProjects || [])
  const ordered = projectGroupsInSharedOrder(coreProjectGroups.value, order)
  return [...ordered.filter(group => pinned.has(group.id)), ...ordered.filter(group => !pinned.has(group.id))]
})
function saveSharedSidebarOrder(patch: SidebarOrder): void {
  if (!activePluginMode.value) void sidebarOrderSync.save(patch).then(saved => {
    if (!saved && workbench.connectionState.value === 'open') setLoadError('排序同步失败，请重新打开列表后重试。')
  })
}
watch(workbench.connectionState, state => {
  if (state === 'open') void sidebarOrderSync.refresh()
  else sidebarOrderSync.reset()
})
if (appRuntime.workspaceControl) watch(appRuntime.workspaceControl.activeId, () => {
  sidebarOrderSync.reset()
  if (workbench.connectionState.value === 'open') void sidebarOrderSync.refresh()
})
function refreshSidebarOrderOnFocus(): void {
  if (workbench.connectionState.value === 'open') void sidebarOrderSync.refresh()
}
watch(sharedSidebarOrder, value => {
  if (value) pinnedSessionIds.value = [...(value.pinnedSessions || [])]
})

const showCoreStartPage = computed(() => !activePluginMode.value && !activeSessionId.value)
/**
 * user:“聊天优先：用户首先看到会话”+
 * (手机端 L1/L2：默认落在会话列表；点开会话进详情，返回键回到列表。
 *  列表覆盖在主区之上，线程保持挂载——切回来滚动位置与输入草稿都还在)。
 */
const mobileChatSurface = ref<'list' | 'detail'>('list')
/** 环境与项目选择面板（手机）。 */
const mobileContextOpen = ref(false)
/** 当前项目的会话组：优先跟着当前会话，其次当前项目，最后第一个项目。 */
const currentProjectGroup = computed(() => {
  const groups = sidebarGroups.value
  const active = activeSessionId.value
  return groups.find(group => group.sessions.some(session => session.id === active))
    ?? groups.find(group => group.id === activeProjectId.value)
    ?? groups[0]
})
/** L3 会话信息页（手机）。 */
const mobileSessionSettingsOpen = ref(false)
/** 重命名会话：长按菜单与 L3 共用同一个小表单。 */
const mobileRenameSessionId = ref<string | null>(null)
const mobileRenameDraft = ref('')
const mobileRenameBusy = ref(false)
/** 与桌面会话栏共用同一份置顶存储，两端各写一份就会互相覆盖。 */
const MOBILE_SESSION_PIN_KEY = 'lamtools-core.sidebar.pinned-projects.sessions'
const pinnedSessionIds = ref<string[]>(loadPinnedSessionIds())
function loadPinnedSessionIds(): string[] {
  if (typeof localStorage === 'undefined') return []
  try {
    const stored = JSON.parse(localStorage.getItem(MOBILE_SESSION_PIN_KEY) || '[]')
    return Array.isArray(stored) ? stored.filter((id): id is string => typeof id === 'string') : []
  } catch {
    return []
  }
}
function persistPinnedSessionIds(): void {
  if (typeof localStorage === 'undefined') return
  try {
    localStorage.setItem(MOBILE_SESSION_PIN_KEY, JSON.stringify(pinnedSessionIds.value))
  } catch {
    // 存储不可用就只在本次运行里保持置顶，不影响会话数据本身。
  }
}
function toggleMobileSessionPin(sessionId: string): void {
  if (!sessionId) return
  pinnedSessionIds.value = pinnedSessionIds.value.includes(sessionId)
    ? pinnedSessionIds.value.filter((id) => id !== sessionId)
    : [...pinnedSessionIds.value, sessionId]
  persistPinnedSessionIds()
  saveSharedSidebarOrder({ pinnedSessions: pinnedSessionIds.value })
}
const mobileSessionRecord = computed(() => sessions.value.find((session) => session.id === activeSessionId.value) || null)
const mobileSessionPinned = computed(() => Boolean(activeSessionId.value && pinnedSessionIds.value.includes(activeSessionId.value)))
// 说明：(本机就是本机；接着电脑时显示“电脑”和真实连接状态)。
const pairedDeviceRevision = ref(0)
const onPairedDeviceChange = () => { pairedDeviceRevision.value++ }
onMounted(() => window.addEventListener('sunday:paired-devices-changed', onPairedDeviceChange))
onBeforeUnmount(() => window.removeEventListener('sunday:paired-devices-changed', onPairedDeviceChange))
const mobileProjectCollapseKey = computed(() =>
  `lamtools-core.mobile-projects.${encodeURIComponent(appRuntime.capabilities.remote?.peer || "local")}`)
const mobileDeviceLabel = computed(() => {
  void pairedDeviceRevision.value
  if (!appRuntime.capabilities.remote) return t('本机 Android')
  return runtimeDeviceName(appRuntime.capabilities.remote.peer) + (remoteLinkDown.value ? ' · ' + t('离线') : '')
})
const mobileDeviceState = computed<'local' | 'remote' | 'offline'>(() => {
  if (!appRuntime.capabilities.remote) return 'local'
  return remoteLinkDown.value ? 'offline' : 'remote'
})
/** L2 顶部栏只在会话详情出现；列表与整版界面各自有自己的头部。 */
const mobileChatHeaderOpen = computed(() => (
  appRuntime.platform === 'mobile'
  && mobileChatSurface.value === 'detail'
  && Boolean(activeSessionId.value)
  && !fullAreaView.value
  && !activePluginMode.value
))
function backToMobileChatList(): void {
  mobileSessionSettingsOpen.value = false
  mobilePageId.value = ''
  mobileTabsOpen.value = false
  mobileChatSurface.value = 'list'
  // 列表页没有任何“页”在场：把原生网页一起收起，避免它压在列表上面。
  void invoke('browser_hide', {}).catch(() => undefined)
}

/**
 * user:“桌面的分屏标签页对于手机来说，等于换页”+
 * “注意出入口，进来页之后要能切、能返回”+(手机没有并排：当前页面就是唯一在眼前的那一页。
 * 空串表示会话本身；抽屉负责切页与返回，关页只影响抽屉里的那一项)。
 */
const mobilePageId = ref('')
const mobileTabsOpen = ref(false)

function openMobilePage(id: string): void {
  mobileTabsOpen.value = false
  if (!id) {
    mobilePageId.value = ''
    return
  }
  const entry = workspace.tabs.value.find((item) => item.tab.id === id)
  if (!entry) return
  workspace.activate(entry.pane, entry.tab.id)
  mobilePageId.value = id

}

/** 把手机网页页的矩形（CSS px → 物理像素）交给原生网页；不可见时缩到 1×1 并隐藏。 */
function syncMobilePageBounds(): void {
  const kept = mobilePageKept.value
  if (!kept || kept.tab.kind !== 'browser') return
  // user:“修”+(旧网页的布局回调即使晚到，也不能把它重新盖到当前页上)。
  if (mobilePageTab.value?.tab.id !== kept.tab.id) return
  const surface = document.querySelector('[data-mobile-page-surface]')
  if (!surface) {
    void browserNative(kept.tab.id, 'bounds', { x: 0, y: 0, width: 1, height: 1, visible: false }).catch(() => undefined)
    return
  }
  const rect = surface.getBoundingClientRect()
  const ratio = window.devicePixelRatio || 1
  void browserNative(kept.tab.id, 'bounds', {
    physical: true,
    x: Math.round(rect.x * ratio),
    y: Math.round(rect.y * ratio),
    width: Math.max(1, Math.round(rect.width * ratio)),
    height: Math.max(1, Math.round(rect.height * ratio)),
    visible: true,
  }).catch(() => undefined)
}

/**
 * user:“进来页之后要能切、能返回”+(页面刚挂上时那一帧还量不到矩形，等它真的进 DOM 再下发布局；
 * 300ms 再补一次，覆盖抽屉关合与主题动画造成的尺寸抖动)。
 */
/** 打开失败时把原因留在地址栏上，而不是让用户对着一块空白。 */
const mobilePageError = ref('')

async function settleMobilePage(): Promise<void> {
  const kept = mobilePageKept.value
  if (!kept || kept.tab.kind !== 'browser') return
  const isCurrent = () => mobilePageTab.value?.tab.id === kept.tab.id
  await nextTick()
  if (!isCurrent()) return
  // user:“修”+(晚到的网页打开结果不能盖住已经切过去的附件或会话)。
  if (kept.tab.resource) {
    try {
      await browserNative(kept.tab.id, 'create', { url: kept.tab.resource })
      if (isCurrent()) mobilePageError.value = ''
    } catch (error) {
      if (isCurrent()) mobilePageError.value = messageFromError(error)
    }
  }
  if (!isCurrent()) return
  watchMobilePageSurface()
  syncMobilePageBounds()
  window.setTimeout(() => { if (isCurrent()) syncMobilePageBounds() }, 320)
}


let mobilePageObserver: ResizeObserver | null = null
function watchMobilePageSurface(): void {
  mobilePageObserver?.disconnect()
  mobilePageObserver = null
  if (typeof ResizeObserver === 'undefined') return
  const surface = document.querySelector('[data-mobile-page-surface]')
  if (!surface) return
  mobilePageObserver = new ResizeObserver(() => syncMobilePageBounds())
  mobilePageObserver.observe(surface)
}

function reloadMobilePage(): void {
  const kept = mobilePageKept.value
  if (!kept || kept.tab.kind !== 'browser') return
  void browserNative(kept.tab.id, 'reload').catch(() => undefined)
}

function leaveMobilePage(): void {
  const kept = mobilePageKept.value
  mobilePageId.value = ''
  mobileTabsOpen.value = false
  // user:“网页收不起来，收起来了仍出现”+(收起必须由宿主按自己的 key 记账执行：
  // 走前端映射时只要有一处对不上，命令就被吞掉、网页继续浮在会话上。先按 key 收，
  // 再“全部收起”兜底，任何一张遗留的网页都不会盖住对话)。
  if (kept && kept.tab.kind === 'browser') {
    void invoke('browser_hide', { key: kept.tab.id }).catch(() => undefined)
  }
  void invoke('browser_hide', {}).catch(() => undefined)
  mobilePageObserver?.disconnect()
  mobilePageObserver = null
}

function closeMobilePage(id: string): void {
  const entry = workspace.tabs.value.find((item) => item.tab.id === id)
  if (!entry) return
  if (entry.tab.kind === 'browser') void invoke('browser_release', { key: entry.tab.id }).catch(() => undefined)
  const pane = workspace.state.panes[entry.pane]
  if (pane && pane.tabs.length <= 1) workspace.closePane(entry.pane)
  else workspace.closeTab(entry.pane, entry.tab)
  if (mobilePageId.value === id) mobilePageId.value = ''
}

/** 返回键的落点：先出页、再回列表——两个出口都留在原位，不放一个“关掉一切”的合并动作。 */
function onMobileChatBack(): void {
  if (mobilePageId.value) {
    leaveMobilePage()
    return
  }
  backToMobileChatList()
}

// 页被关掉（抽屉里点了叉，或宿主回收）时，别把人留在一个已经不存在的页上。
// 窗口尺寸/方向变了，原生网页要跟着换矩形，否则会停在旧位置盖住内容。
if (typeof window !== 'undefined') {
  window.addEventListener('resize', () => { if (mobilePageTab.value) syncMobilePageBounds() })
}
// 换会话等于换了上下文：页面属于上一个会话，留着只会让人切到不相干的页。
watch(activeSessionId, () => {
  mobilePageId.value = ''
  mobileTabsOpen.value = false
})

/** Agent 开的页记在这里，让“新增标签自动换页”跳过它们（见 workspace 建好后的 watcher）。 */
const mobileQuietTabIds = new Set<string>()
const mobileChatListOpen = computed(() => (
  appRuntime.platform === 'mobile'
  && mobileChatSurface.value === 'list'
  && !fullAreaView.value
  && !activePluginMode.value
))
watch(mobileChatListOpen, visible => { if (visible) void sidebarOrderSync.refresh() })
const mobileSundayOpen = computed(() => mobileChatHeaderOpen.value
  && isProtagonistSession(activeSessionId.value || '') && !mobilePageId.value)
const mobileNavActive = computed<MobileNavKey>(() => {
  if (fullAreaView.value || activePluginMode.value) return 'settings'
  return mobileSundayOpen.value ? 'sunday' : 'chat'
})
function openMobileSession(id: string): void {
  void selectSession(id)
  mobileChatSurface.value = 'detail'
}
async function createMobileSession(): Promise<void> {
  const group = currentProjectGroup.value
  if (!group) {
    // 还没有项目：会话必须挂在项目下，先建项目。
    openProjectCreate()
    return
  }
  await createMobileSessionIn(group.id)
}
// user:“新建会话的键应该在项目旁边吧？”+(顶部那枚 + 建在当前项目；项目标题旁那枚 + 建在
// 它自己这一组，建完直接进会话，不用先切项目)。
async function createMobileSessionIn(projectId: string): Promise<void> {
  const group = coreProjectGroups.value.find(item => item.id === projectId) ?? currentProjectGroup.value
  if (!group) {
    openProjectCreate()
    return
  }
  if (activePluginSurface.value?.sidebar?.onNewSession) {
    handleSidebarNewSession(group.id)
    mobileChatSurface.value = 'detail'
    return
  }
  // user:“新建会话后直接进入会话”+(建成功才进详情；失败留在列表，错误另有提示)。
  const before = activeSessionId.value
  await createProjectSession(group.id)
  if (activeSessionId.value && activeSessionId.value !== before) mobileChatSurface.value = 'detail'
}
// user:“以及连接的入口在哪里？点击选择环境应该提供入口，这样才够直觉”+
// (「运行环境」面板里的「连接电脑」落到 设置 → 设备连接：扫码/粘贴票据、连接状态、
//  断线重连都在那一页，不再要求用户自己翻设置)。
function openMobileConnect(): void {
  mobileContextOpen.value = false
  openSettings('account')
}
function openMobileProjectCreate(): void {
  mobileContextOpen.value = false
  openProjectCreate()
}
// user:“每个环境下支持新建和重命名项目、查看项目会话、项目排序与置顶、归档及删除”+
// (手机没有抽屉：长按项目行把项目管理接在这里，设置页与删除都沿用现有实现)。
function openMobileProjectMenu(projectId: string, event: Event): void {
  openContextMenu({
    event: event as MouseEvent,
    ariaLabel: t('项目操作'),
    items: [
      { label: t('项目设置'), action: () => { mobileContextOpen.value = false; openProjectActions(projectId) } },
      { label: t('重命名项目'), action: () => { mobileContextOpen.value = false; openProjectRename(projectId) } },
      { label: t('删除项目'), action: () => { mobileContextOpen.value = false; deleteProject(projectId) } },
    ],
  })
}
// user:“长按置顶、重命名、归档、删除等操作”+(重命名、置顶、导出、删除；
// 归档/静音需要后端保存会话状态，先不摆一个点了没反应的入口)。
function openMobileSessionMenu(sessionId: string, event: Event): void {
  if (isProtagonistSession(sessionId)) return
  const pinned = pinnedSessionIds.value.includes(sessionId)
  openContextMenu({
    event: event as MouseEvent,
    ariaLabel: t('会话操作'),
    items: [
      { label: t('重命名'), action: () => openMobileRename(sessionId) },
      { label: pinned ? t('取消置顶') : t('置顶会话'), action: () => toggleMobileSessionPin(sessionId) },
      { label: t('导出会话（Markdown）'), action: () => { void exportSession(sessionId, 'markdown') } },
      { label: t('删除会话'), action: () => deleteMobileSession(sessionId) },
    ],
  })
}
// user:“顶部 `···` 更多菜单”+(会话信息、导出、删除；搜索聊天记录/任务记录/文件与资源要后端聚合，先不摆空按钮)。
const sundayHistoryMode = ref<'reset' | 'archives' | null>(null)
const sundayHistoryThread = ref('')
function openSundayHistory(threadId: string, mode: 'reset' | 'archives') {
  sundayHistoryThread.value = threadId
  sundayHistoryMode.value = mode
}
function refreshPersonalHistory(threadId: string) {
  if (activeSessionId.value === threadId) void selectSession(threadId)
}
function openMobileChatMenu(event: Event): void {
  const sessionId = activeSessionId.value
  if (!sessionId) return
  // 顶栏按钮触发的菜单贴着按钮展开，不跟着点击坐标跑到屏幕外。
  const trigger = event.currentTarget instanceof HTMLElement ? event.currentTarget : null
  const rect = trigger?.getBoundingClientRect()
  if (isProtagonistSession(sessionId)) {
    openContextMenu({
      event: event as MouseEvent,
      anchor: rect ? { type: 'rect', left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom } : undefined,
      ariaLabel: 'Sunday',
      items: [{ label: t(mobileComposerOptionsOpen.value ? '收起输入设置' : '输入设置'), action: () => { mobileComposerOptionsOpen.value = !mobileComposerOptionsOpen.value } }, { label: t('导出会话（Markdown）'), action: () => { void exportSession(sessionId, 'markdown') } }, { label: t('sundayHistoryReset'), action: () => openSundayHistory(sessionId, 'reset') }, { label: t('sundayHistoryArchives'), action: () => openSundayHistory(sessionId, 'archives') }],
    })
    return
  }
  openContextMenu({
    event: event as MouseEvent,
    anchor: rect ? { type: 'rect', left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom } : undefined,
    ariaLabel: t('会话操作'),
    items: [
      { label: t(mobileComposerOptionsOpen.value ? '收起输入设置' : '输入设置'), action: () => { mobileComposerOptionsOpen.value = !mobileComposerOptionsOpen.value } },
      { label: t('会话信息'), action: () => { mobileSessionSettingsOpen.value = true } },
      { label: t('导出会话（Markdown）'), action: () => { void exportSession(sessionId, 'markdown') } },
      { label: t('删除会话'), action: () => deleteMobileSession(sessionId) },
    ],
  })
}
function deleteMobileSession(sessionId: string): void {
  if (!sessionId) return
  // 删除后回列表：不把用户留在一个已经不存在的会话详情上。
  if (activeSessionId.value === sessionId) {
    mobileSessionSettingsOpen.value = false
    mobileRenameSessionId.value = null
    mobileChatSurface.value = 'list'
  }
  deleteSession(sessionId)
}
function exportMobileActiveSession(): void {
  if (activeSessionId.value) void exportSession(activeSessionId.value, 'markdown')
}
function openMobileRename(sessionId: string): void {
  if (isProtagonistSession(sessionId)) return
  if (!sessionId) return
  const session = sessions.value.find((item) => item.id === sessionId)
  mobileRenameSessionId.value = sessionId
  mobileRenameDraft.value = session?.title || ''
}
async function submitMobileRename(): Promise<void> {
  const sessionId = mobileRenameSessionId.value
  const title = mobileRenameDraft.value.trim()
  if (!sessionId || !title || mobileRenameBusy.value) return
  mobileRenameBusy.value = true
  try {
    await renameSession(sessionId, title)
    setRuntimeStatus(t('会话已重命名'))
    mobileRenameSessionId.value = null
  } catch (error) {
    composerErrorText.value = messageFromError(error)
  } finally {
    mobileRenameBusy.value = false
  }
}
let mobileNavRevision = 0
function onMobileNavSelect(key: MobileNavKey): void {
  if (key === 'sunday' && !protagonistSession.value) return
  if (key === 'settings' && fullAreaView.value === 'settings') {
    settingsRef.value?.handleMobileBack()
    return
  }
  // The draft guard owns the whole transition.
  requestSettingsNavigation(() => {
    const revision = ++mobileNavRevision
    mobileContextOpen.value = false
    mobileSessionSettingsOpen.value = false
    mobileRenameSessionId.value = null
    if (mobilePageId.value) leaveMobilePage()
    mobileTabsOpen.value = false
    mobileMoreChild.value = null
    if (key === 'settings') {
      settingsSection.value = undefined
      settingsPairOnOpen.value = false
      fullAreaView.value = 'settings'
      return
    }
    const finish = () => {
      if (revision !== mobileNavRevision) return
      fullAreaView.value = null
      if (key === 'chat') {
        backToMobileChatList()
        return
      }
      const target = protagonistSession.value
      if (!target) return
      mobileChatSurface.value = 'detail'
      if (activeSessionId.value !== target.id) void selectSession(target.id)
    }
    if (activePluginMode.value) {
      void selectAppMode(coreAppMode).then(finish).catch(error => { composerErrorText.value = messageFromError(error) })
    } else finish()
  })
}
const shouldHideComposer = computed(() => Boolean(fullAreaView.value) || showCoreStartPage.value || mobileChatListOpen.value || readPluginSurface(activePluginSurface.value?.hideComposer, false) || Boolean(splitEnabled.value && !workspace.state.hidden && workspace.state.mainTab) || Boolean(appRuntime.platform === 'mobile' && mobilePageId.value))
const recentCoreProjects = computed<CoreRecentProject[]>(() => {
  const projectsById = new Map(ordinaryProjects.value.map((project) => [project.id, project]))
  return recentProjectOpenings.value.flatMap((entry): CoreRecentProject[] => {
    const project = projectsById.get(entry.id)
    return project ? [{ ...entry, name: project.name, workRoot: project.workRoot }] : []
  })
})
const sidebarGroups = computed(() => {
  const sidebar = activePluginSurface.value?.sidebar
  return sidebar ? readPluginSurface(sidebar.groups, []) : coreProjectGroups.value
})
const sidebarHasProjects = computed(() => {
  const sidebar = activePluginSurface.value?.sidebar
  return sidebar
    ? readPluginSurface(sidebar.hasProjects, sidebarGroups.value.length > 0)
    : ordinaryProjects.value.length > 0
})
const sidebarActiveSessionId = computed(() => {
  const sidebar = activePluginSurface.value?.sidebar
  return sidebar
    ? readPluginSurface(sidebar.activeSessionId, undefined)
    : (activeSessionId.value || undefined)
})
const sidebarNewSessionLabel = computed(() => {
  const sidebar = activePluginSurface.value?.sidebar
  return sidebar ? readPluginSurface(sidebar.newSessionLabel, t("新建")) : t("新建会话")
})
const sidebarAllowProjectNewSession = computed(() => {
  const sidebar = activePluginSurface.value?.sidebar
  return sidebar ? readPluginSurface(sidebar.allowProjectNewSession, false) : true
})
const sidebarAllowProjectDelete = computed(() => {
  const sidebar = activePluginSurface.value?.sidebar
  return sidebar ? readPluginSurface(sidebar.allowProjectDelete, false) : true
})
const sidebarAllowProjectClick = computed(() => {
  const sidebar = activePluginSurface.value?.sidebar
  return sidebar ? readPluginSurface(sidebar.allowProjectClick, false) : true
})
const sidebarAllowProjectContextMenu = computed(() => {
  const sidebar = activePluginSurface.value?.sidebar
  return sidebar ? readPluginSurface(sidebar.allowProjectContextMenu, false) : true
})
const sidebarAllowSessionDelete = computed(() => {
  const sidebar = activePluginSurface.value?.sidebar
  return sidebar ? readPluginSurface(sidebar.allowSessionDelete, false) : true
})
const sidebarAllowSessionContextMenu = computed(() => {
  const sidebar = activePluginSurface.value?.sidebar
  return sidebar ? readPluginSurface(sidebar.allowSessionContextMenu, false) : true
})
const sidebarPrimaryActionLabel = computed(() => (
  activePluginSurface.value?.sidebar
    ? readPluginSurface(activePluginSurface.value.sidebar.primaryActionLabel, '')
    : t("新建项目")
))
const activeSessionTitle = computed(() => (
  activeSessionId.value
    ? (sessions.value.find((session) => session.id === activeSessionId.value)?.title || 'Session')
    : ''
))
const selectedProject = computed(() => (
  projects.value.find((project) => project.id === selectedProjectId.value) || null
))
// 项目没了（删除或取消选择）时，项目设置页跟着退出，别把主区留在空白页上。
watch(selectedProject, (project) => {
  if (!project && fullAreaView.value === 'project') closeFullArea()
})
const activeProjectId = computed(() => {
  const session = sessions.value.find((item) => item.id === activeSessionId.value)
  const workRoot = session?.metadata?.work_root
  if (typeof workRoot !== 'string') return null
  const project = projects.value.find((p) => p.workRoot === workRoot)
  return project?.id ?? null
})
const activeProject = computed(() => (
  projects.value.find((project) => project.id === activeProjectId.value) || null
))
const projectSettingsSessionId = computed(() => {
  if (!activeSessionId.value || selectedProject.value?.id !== activeProjectId.value) return undefined
  return activeSessionId.value
})
const projectWorkspace = createCoreProjectWorkspaceActions({
  client: projectClient,
  projects,
  sessions,
  activeSessionId,
  selectSession,
})
const busyProjectIds = projectWorkspace.busyProjectIds
const sidebarBusyProjectIds = computed(() => (
  activePluginMode.value ? [] : busyProjectIds.value
))

const liveComposerController = workbench.composer
const approvalController = workbench.approval
const queueController = workbench.queue
const {
  actionMode: composerActionMode,
  commandCatalog,
  commandPalette,
  paletteVisible: commandPaletteVisible,
} = liveComposerController
// 长按终止只在能停/能继续的两态提供：发送态没有可终止的回合。
const composerHoldEnabled = computed(() => composerActionMode.value !== 'send')

/**
 * user:“输入框现在分为完全态和胶囊态，但是胶囊态我说实话并不完善，所以暂时禁用，
 * 任何时候均使用正常态即可”+
 * (胶囊形态整体下线：不论有没有内容、有没有聚焦、是否在运行，输入栏都保持完整形态。
 *  原来的判定条件保留在注释里，胶囊补完后再换回来：
 *  composerActionMode === 'send' && !composerFocused && !composerText.trim() && 没有待发附件)。
 */
const composerCompact = computed(() => false)
const mobileComposerOptionsOpen = ref(false)
watch(activeSessionId, () => { mobileComposerOptionsOpen.value = false })
workbench.setShallowThinking(shallowThinkingEnabled.value)
workbench.setTurnOptionsProvider(async (context) => {
  // user:“做吧”+(在等待插件前固定会话参数，切换聊天不能混入另一会话的模型设置)。
  const controls = { ...executionControls.controls() }
  const turnOptions = { ...executionControls.turnOptions() }
  const pluginOptionsPromise = activePluginSurface.value?.turnOptions?.()
  // user:“全修”+(编辑提交只读发送参数，避免设置写入改变打开编辑时的历史版本)。
  if (!context?.historicalEdit) void persistSessionComposerControls(controls)
  const pluginOptions = await pluginOptionsPromise || {}
  const {
    permission_preset: _permissionPreset,
    active_tier: _activeTier,
    tier_tools: _tierTools,
    approval_policy: _approvalPolicy,
    allow_access_outside_workdir: _allowOutsideWorkdir,
    ...safePluginOptions
  } = pluginOptions
  return { ...turnOptions, ...safePluginOptions }
})
workbench.setComposerCallbacks({
  // user:“做吧”+(点击与回车发送共用附件、审批和模型校验)。
  canSubmit: () => {
    if (composerTakenOver.value) return false
    if (hasBlockingFailure.value || /pending:\/\//.test(composerText.value)) {
      composerErrorText.value = t('附件尚未准备好，请重试或移除失败的引用')
      return false
    }
    // user:“我这里显示的是暂无可用模型”+(模型还没读到过就拦着不让发，等于把一次时序
    // 失败升级成「发不出消息」。只有确认读到「没有模型」才拦，没读到就放行让核心回答)。
    if (!activePluginMode.value && startupLoad.value.models && availableModels.value.length === 0) {
      showToast('error', t('请先添加供应商/模型（设置 → 模型与供应商）'), 8000)
      return false
    }
    return true
  },
  onError: (text) => { composerErrorText.value = text },
  onStatusText: setRuntimeStatus,
  onTurnStarted: refreshSessions,
  onSubmissionAccepted: (submission) => {
    if (submission.ownsDraft) removeSubmittedAttachments(submission.threadId, submission.attachments)
  },
  // user:“做吧”+(重新编辑失败消息时恢复真实附件托盘，而不是只恢复不可见的发送参数)。
  onRestoreAttachments: (items) => {
    for (const file of items) {
      if (file.type !== 'attachment') continue
      addUploaded({ id: file.attachment_id, path: file.path, filename: file.filename || t('附件'),
        mime_type: file.mime_type || 'application/octet-stream', size: file.size || 0,
        preview_type: file.preview_type || 'external', status: 'uploaded' })
    }
  },
})
watch(shallowThinkingEnabled, (value) => workbench.setShallowThinking(value))
const composerHighlightSegments = computed(() => (
  buildCoreComposerHighlightSegments(composerText.value, commandCatalog.value)
))
const hasComposerRecognizedCommand = computed(() => (
  composerHighlightSegments.value.some((segment) => segment.command)
  && composerHighlightSegments.value.every((segment) => segment.command || !segment.text.trim())
))

const { activeGoal, goalError, refreshGoal, handleCancelGoal } = useCoreGoals({
  activeSessionId,
  requestRpc: appRuntime.requestRpc,
})
const { messages, processExpandedIds, toggleProcess, hasMoreHistory, historyBuffered, loadMoreHistory, loadHistoryAround } = workbench
const { tasks: delegatedTasks, recentOutcomes: recentDelegationOutcomes, activeTasks: activeDelegatedTasks, error: delegationError, nextBefore: delegationNext, refresh: refreshDelegations, more: moreDelegations } = useSundayDelegations({
  sessionId: activeSessionId, connection: workbench.connectionState, lastEvent: workbench.lastEvent, requestRpc: workbench.requestRpc,
})
const personalAssistantTyping = computed(() => {
  if (!activeTurnRunning.value) return false
  const last = messages.value.at(-1)
  if (last?.role !== 'assistant') return false
  const answer = last.answerPart
  return Boolean(answer?.partType === 'model_text' && answer.status === 'running' && answer.content)
})
const historyLoading = computed(() => (
  Boolean(activeSessionId.value)
  && historyLoadingSessionId.value === activeSessionId.value
))
const isEmptySession = computed(() => (
  Boolean(activeSessionId.value)
  && !activePluginMode.value
  && !historyLoading.value
  && messages.value.length === 0
))
// user:“在胶囊和输入框中间放标志语”+(一句话说明这个模式会怎么对待这条会话)。
// user:“把智能模式隐藏掉，从下个版本开始，仅聊天和工作模式”+(只有两种模式，标语表
// 也只剩两条；auto 那句的翻译留在语言包里，界面不再有地方渲染它)。
const EMPTY_SESSION_SLOGANS: Record<string, string> = {
  chat: '畅所欲言',
  work: '准备好了，随时效劳！',
}
const emptySessionSlogan = computed(() => (
  isProtagonistSession(activeSessionId.value || '')
    ? '你好，欢迎来到 sunday'
    : EMPTY_SESSION_SLOGANS[activeMode.value] || EMPTY_SESSION_SLOGANS.work
))

const visibleSubmissions = computed(() => liveComposerController.submissions.value.filter(
  submission => submission.threadId === activeSessionId.value && !submission.displayed,
))
const stepGroups = computed(() => resolveChecklistGroups(messages.value, snapshot.value?.core?.task_plan))

// user:“主区无需标签”+(主区保持原有标题，新增内容由独立分屏宿主管理)。
const splitStorageKey = computed(() => `${settingsStorageKey}:split-workspace`)
const splitWorkRoot = computed(() => currentWorkRoot() || activeProject.value?.workRoot || selectedProject.value?.workRoot || '')
const workspace = useWorkspace(splitStorageKey, splitWorkRoot, computed(() => activeProjectId.value ?? selectedProjectId.value), {
  onInsufficient: () => showToast('error', t('当前窗口太小，无法分屏')),
})
// user:“搭配这个测评，实现”辅助对话”功能”+(独立侧屏承接自由对话与选文追问，不切换主区会话)。
const auxiliaryWorkspace = createAuxiliaryWorkspace(workspace, {
  transport, modelId: selectedModelId, models: modelOptions, sourceSessionId: activeSessionId,
  executionModels: availableModels, thinkingMode: selectedThinkingMode, files: appRuntime.capabilities.files, request: appRuntime.request,
  shallowThinking: shallowThinkingEnabled,
  modelOptionsForView: view => coreModelSelectOptions({ models: availableModels.value, providers: availableProviders.value, groups: modelGroups.value, view, defaultModel: defaultModel.value }),
  workRoot: splitWorkRoot, projectId: computed(() => activeProjectId.value ?? selectedProjectId.value),
  openMain: selectSession, jump: jumpToStudyMark, refreshSessions,
})
if (appRuntime.platform !== 'mobile') provide(AuxiliaryWorkspaceKey, auxiliaryWorkspace)
const splitDocuments = createSplitDocuments()
const splitShellStyle = ref<Record<string, string>>({})
const splitDirtyTabs = ref(new Set<string>())
function setSplitDirty(id: string, value: boolean) { if (value) splitDirtyTabs.value.add(id); else splitDirtyTabs.value.delete(id) }
// user:“这是什么情况”+(panes 始终包含 main，只应统计除 main 之外的辅助分屏数量；没有辅助分屏、浮层且主区为 Agent 时不启用分屏宽度锁定，让主区自然铺满 100%)
const splitPaneCount = computed(() => Object.keys(workspace.state.panes).filter(id => id !== 'main').length)
const splitEnabled = computed(() => splitPaneCount.value > 0 || workspace.floats.value.length > 0 || Boolean(workspace.state.mainTab))
// user:“做全”+(从 Study、Workflow 等插件模式进入 Browser 时也能看到标签，回去保留原页面)。
// user:“会话工具正常用分屏打开，不需要直接切到broswermode”+(插件模式也显示已打开的会话工具分屏)。
const desktopWorkspaceVisible = computed(() => appRuntime.platform !== 'mobile' && !fullAreaView.value
  && (!activePluginMode.value || workspace.state.layout === 'browser'
    || workspace.tabs.value.some(({ tab, pane }) => pane !== 'main' && pane !== 'float' && tab.kind === 'page' && tab.resource.startsWith('tool:'))))
const viewingCompletion = computed(() => {
  const id = activeSessionId.value
  const chatVisible = desktopWorkspaceVisible.value && !activePluginMode.value
    && !showOnboarding.value && !firstRunSetupVisible.value
    && !shellRef.value?.desktopLeftDrawerOverlayShown && !shellRef.value?.rightDrawerModal
    && workspace.state.layout !== 'browser'
    && (workspace.state.hidden || !workspace.state.mainTab)
    && threadScroll.atBottom.value
  return loadedCompletion(sessions.value.find(row => row.id === id), snapshot.value, chatVisible, historyLoading.value)
})
// The active transcript can settle before the busy-list poll would fire.
if (appRuntime.platform === 'desktop') {
  watch([activeSessionId, latestStatus], ([id, status], [previousId, previousStatus]) => {
    if (id && id === previousId && status === 'completed' && previousStatus !== 'completed'
      && startupLoad.value.sessions && snapshot.value?.thread_id === id) {
      void refreshSessions().catch(() => undefined)
    }
  })
}
const unreadCompletionIds = appRuntime.platform === 'desktop'
  ? useCompletionReminders(sessions, computed(() => startupLoad.value.sessions), viewingCompletion, () => {
    const el = threadScrollEl.value
    return Boolean(el?.isConnected && !el.closest('[inert]') && el.clientWidth > 0 && el.clientHeight > 0
      && el.getClientRects().length && getComputedStyle(el).visibility === 'visible')
  })
  : undefined
const desktopBrowserActive = computed(() => desktopWorkspaceVisible.value && splitEnabled.value && !workspace.state.hidden && workspace.state.layout === 'browser')
const mobilePageTabs = computed<MobileTabItem[]>(() => workspace.tabs.value
  .filter((entry) => entry.tab.kind !== 'agent')
  .map((entry) => ({
    id: entry.tab.id,
    title: String(entry.tab.title || entry.tab.resource || ''),
    kind: String(entry.tab.kind),
  })))
const mobilePageEntry = computed(() => mobilePageTabs.value.find((item) => item.id === mobilePageId.value) || null)
/** 正在显示的那一页（整条 tab 记录，供整页容器渲染）。 */
const mobilePageTab = computed(() => workspace.tabs.value.find((entry) => entry.tab.id === mobilePageId.value) || null)
/**
 * user:“从会话切到别的页再切回来，网页还在原处，不会白屏”+(页容器用 v-show 而不是 v-if：
 * 回会话时只把网页隐藏，不销毁原生 webview；否则每次回来都要重新加载，滚动位置也丢)。
 */
const mobilePageKept = ref<{ tab: SplitTab; pane: string } | null>(null)
watch(mobilePageTab, async (entry, previous) => {
  // user:“修”+(切到附件、会话或另一张网页时，先收起离开的原生网页)。
  if (previous?.tab.kind === 'browser' && previous.tab.id !== entry?.tab.id) {
    mobilePageObserver?.disconnect()
    mobilePageObserver = null
    await invoke('browser_hide', { key: previous.tab.id }).catch(() => undefined)
  }
  if (!entry || mobilePageTab.value?.tab.id !== entry.tab.id) return
  mobilePageKept.value = { tab: entry.tab, pane: entry.pane }
  if (entry.tab.kind === 'browser') void settleMobilePage()
}, { immediate: true })
const mobilePageTitle = computed(() => mobilePageEntry.value?.title || '')
watch(mobilePageTabs, (list) => {
  if (mobilePageId.value && !list.some((item) => item.id === mobilePageId.value)) {
    mobilePageId.value = ''
  }
})

/**
 * user:“网页搜索时不应该去自动跳到分屏，而是收进标签页抽屉……不影响用户点击部分需要分屏
 * 打开的附件”+(两条来路分开处理：Agent 自己开的页只进抽屉；用户点附件/链接开出来的页，
 * 用户本来就等着看它，直接换到那一页)。
 */
let knownMobileTabIds = new Set(workspace.tabs.value.map((entry) => entry.tab.id))
watch(workspace.tabs, (list) => {
  const target = localModelDownloadFocus.value
  if (target && !list.some(({ tab }) => tab.id === target.tabId)) localModelDownloadFocus.value = null
  const fresh = list.filter((entry) => !knownMobileTabIds.has(entry.tab.id))
  knownMobileTabIds = new Set(list.map((entry) => entry.tab.id))
  if (!fresh.length) return
  if (appRuntime.platform !== 'mobile') return
  const userOpened = fresh.filter((entry) => entry.tab.kind !== 'agent' && !mobileQuietTabIds.has(entry.tab.id))
  for (const entry of fresh) mobileQuietTabIds.delete(entry.tab.id)
  if (!userOpened.length) return
  openMobilePage(userOpened[userOpened.length - 1].tab.id)
})
function activateSplitMain(event: Event) { if (event.target instanceof Element && event.target.closest('.workspace-main, .composer-root--floating')) workspace.state.activePane = 'main' }
const openSubAgentRef = ref<CoreSubAgentRef | null>(null)
const openSubAgentRun = computed(() => openSubAgentRef.value ? selectCoreSubAgentRun(messages.value, openSubAgentRef.value) : undefined)
// 每个会话共享同一份监督者记录：卡片、分屏和后台工作指示器同时刷新，
// 不以分屏是否打开为条件。只在会话/连接边界拉取，并保持原有低频轮询。
let subAgentRecordsTimer: ReturnType<typeof setInterval> | null = null
let subAgentRecordsGeneration = 0
// 打开分屏的身份只用于导航。监督者刷新按会话/连接边界触发，
// 不 watch 每帧重建的运行快照，避免流式期间重复 RPC。
const openSubAgentIdentity = computed(() => subAgentRunIdentity(openSubAgentRun.value))

/** 已删除的子代理身份（右栏列表的过滤依据）。删除是"这次会话里不再为它占位"：
 *  按身份而不是名字记，避免同名的新一轮委派被上一次的删除顺手隐藏。 */
const dismissedSubAgentIdentities = ref<string[]>([])

/**
 * 删除一个已结束的子代理：唯一一次调用，参数按后端契约（payload.name）。
 * 运行中 / 等待中的成员没有删除入口，这里再挡一次；失败只提示，不假装已删除。
 */
async function deleteSubAgentRun(run: CoreSubAgentRun): Promise<void> {
  const name = String(run?.name || '').trim()
  const identity = subAgentRunIdentity(run)
  if (!name || !identity) return
  if (run.status === 'running' || run.status === 'pending') return
  const threadId = String(activeSessionId.value || '').trim()
  try {
    await requestConfigOperation('sub_agent.delete', { thread_id: threadId, name })
    dismissedSubAgentIdentities.value = [...dismissedSubAgentIdentities.value, identity]
    if (openSubAgentIdentity.value === identity) closeSubAgentPane()
    void refreshSubAgentRecords()
  } catch (error) {
    setRuntimeStatus(error instanceof Error ? error.message : String(error))
  }
}

async function refreshSubAgentRecords(): Promise<void> {
  const threadId = String(activeSessionId.value || '').trim()
  if (!threadId) return
  const generation = ++subAgentRecordsGeneration
  try {
    const result = await requestConfigOperation('sub_agent.list', { thread_id: threadId }) as {
      items?: CoreSubAgentDurableRecord[]
    }
    const next: Record<string, CoreSubAgentDurableRecord> = {}
    for (const item of result?.items ?? []) {
      if (item && typeof item.name === 'string') next[item.name.trim().toLowerCase()] = item
    }
    if (generation !== subAgentRecordsGeneration || activeSessionId.value !== threadId) return
    workbench.setSubAgentRecords(threadId, next)
  } catch {
    // 读取失败保留这次会话上一次成功的状态，不把未知情况猜成运行中。
  }
}

function syncSubAgentRecordsPolling(): void {
  subAgentRecordsGeneration += 1
  const threadId = String(activeSessionId.value || '')
  if (subAgentRecordsTimer) {
    clearInterval(subAgentRecordsTimer)
    subAgentRecordsTimer = null
  }
  if (!threadId || workbench.connectionState.value !== 'open') return
  void refreshSubAgentRecords()
  subAgentRecordsTimer = setInterval(() => { void refreshSubAgentRecords() }, 10_000)
}

watch([activeSessionId, workbench.connectionState], () => syncSubAgentRecordsPolling(), { immediate: true })
onBeforeUnmount(() => {
  if (subAgentRecordsTimer) clearInterval(subAgentRecordsTimer)
  subAgentRecordsTimer = null
})

type SubAgentOpenRequest = CoreSubAgentRef | string | { ref?: CoreSubAgentRef | string; pane?: string }

/** user:“若不存在分屏，则展开一个分屏并显示”+(子代理标签只进辅助分屏：主区的 agent 标签按设计是隐藏的，
 *  加进主区等于没开；已经开过同一子代理就切过去，不重复开)。 */
function subAgentPane(preferred?: string): string | null {
  const existing = pickSubAgentPane(Object.keys(workspace.state.panes), workspace.state.activePane, preferred)
  if (existing) return existing
  if (workspace.state.hidden) workspace.show()
  const created = workspace.split(workspace.state.activePane || 'main', 'right')
  return created && created !== 'main' ? created : null
}

/** user:“点击子代理的时候若存在分屏则向分屏添加一个子代理标签页…页眉同时作为下拉框，可切换到别的子代理”+
 *  (下拉只负责报一个 ref：标签的查找、创建和切换全部收在这里，聊天卡片/右栏/页眉三个入口同一套行为)。 */
function openSubAgentPane(request: SubAgentOpenRequest): void {
  const wrapped = Boolean(request && typeof request === 'object' && 'ref' in request)
  const raw = wrapped ? (request as { ref?: CoreSubAgentRef | string }).ref : request
  const preferredPane = wrapped ? (request as { pane?: string }).pane : undefined
  const ref: CoreSubAgentRef = typeof raw === 'string'
    ? { subSessionId: raw, name: '' }
    : raw && typeof raw === 'object'
      ? {
          subSessionId: String((raw as CoreSubAgentRef).subSessionId || (raw as { id?: string }).id || ''),
          name: String((raw as CoreSubAgentRef).name || ''),
        }
      : { subSessionId: '', name: '' }
  if (!ref.subSessionId && !ref.name) return
  openSubAgentRef.value = ref
  const run = selectCoreSubAgentRun(messages.value, ref)
  const sessionId = activeSessionId.value || ''
  const resource = String(run?.subSessionId || run?.id || ref.subSessionId || '')
  const title = String(run?.name || ref.name || '子代理').trim() || '子代理'
  // 主区里的 agent 标签按设计是隐藏的：它不算“已经打开”，否则点了会看不见。
  const existing = workspace.tabs.value.find(({ tab, pane }) => pane !== 'main' && subAgentTabMatches(tab, ref, run, sessionId))
  if (existing) {
    if (existing.pane === 'float') workspace.focusFloat(existing.tab.id)
    else workspace.activate(existing.pane, existing.tab.id)
    return
  }
  const pane = subAgentPane(preferredPane)
  if (!pane) return
  workspace.add('agent', resource, title, pane, sessionId)
}

function closeSubAgentPane(): void {
  openSubAgentRef.value = null
}

// 解析不到就收起：换会话、历史分页把该子代理卸载、记录被清理时都会走到这里。
watch(openSubAgentIdentity, (identity) => {
  if (!identity && openSubAgentRef.value) openSubAgentRef.value = null
})
// user:“来自其他聊天 · Agent · 提问与审批请回到来源聊天处理。这种东西不要出现了 该关就关，切回去再显示”+
// (按来源会话暂存子代理分屏标签：离开来源会话时关闭分屏，切回来源会话时再恢复显示)。
const parkedSubAgentTabs = new Map<string, Array<{ resource: string; title: string; pane: string }>>()
function syncSubAgentTabsForSession(nextSessionId: string): void {
  for (const entry of [...workspace.tabs.value]) {
    const { tab, pane } = entry
    if (tab.kind !== 'agent' || tab.id === 'agent-main') continue
    const owner = tab.sessionId || ''
    if (owner === nextSessionId) continue
    if (owner) {
      const list = parkedSubAgentTabs.get(owner) ?? []
      if (!list.some(item => item.resource === tab.resource)) {
        list.push({ resource: tab.resource, title: tab.title, pane })
      }
      parkedSubAgentTabs.set(owner, list)
    }
    workspace.closeTab(pane, tab)
  }
  if (!nextSessionId) return
  const restore = parkedSubAgentTabs.get(nextSessionId)
  if (!restore?.length) return
  parkedSubAgentTabs.delete(nextSessionId)
  for (const item of restore) {
    const paneExists = Boolean(workspace.state.panes[item.pane])
    const target = paneExists && item.pane !== 'main' ? item.pane : subAgentPane()
    if (!target) continue
    workspace.add('agent', item.resource, item.title, target, nextSessionId)
  }
}

watch(activeSessionId, (nextSessionId) => {
  closeSubAgentPane()
  // 删除只对当前会话生效：换会话后由新会话自己的记录决定列表内容。
  dismissedSubAgentIdentities.value = []
  syncSubAgentTabsForSession(nextSessionId || '')
}, { immediate: true })


// Messages the backend already replaced with a context summary: their original
// text is gone, so edit/fork/rollback must not be offered.
const lockedMessageIds = computed(() => lockedMessageIdsBeforeCompaction(messages.value))
function readMessageEditBasis() {
  // user:“全修”+(编辑以正在显示的原会话快照为准，正在切换时不接受待替换请求)。
  const current = snapshot.value
  if (current && current.thread_id === activeSessionId.value) {
    return { threadId: current.thread_id, revision: snapshotRevision(current) }
  }
}

provideCorePluginModeContext({
  transport,
  requestRpc: requestConfigOperation,
  requestDirectRpc: (method, params) => appRuntime.requestRpc(method, params || {}),
  projectClient,
  projects,
  sessions,
  selectedProjectId,
  activeSessionId,
  selectedProject,
  activeProjectId,
  activeProject,
  currentWorkRoot,
  setSelectedProjectId: (id) => { selectedProjectId.value = id },
  selectSession,
  refreshSessions,
  setRuntimeStatus,
  availableModels,
  selectedModelId,
  permissionPreset,
  composerText,
  lastEvent,
  chat: {
    hasMoreHistory,
    loadMoreHistory,
    messages,
    processExpandedIds,
    toggleProcess,
    activeTurnId,
    activeTurnRunning,
    lockedMessageIds,
    readEditBasis: readMessageEditBasis,
    onDecisionSelect: async (payload) => {
      await approvalController.handleDecision(
        payload as Parameters<typeof approvalController.handleDecision>[0],
      )
    },
    onForkMessage: (payload) => handleForkMessage(
      payload as Parameters<typeof handleForkMessage>[0],
    ),
    onRollbackMessage: (payload) => handleRollbackMessage(
      payload as Parameters<typeof handleRollbackMessage>[0],
    ),
    onEditMessage: (payload) => handleEditMessage(
      payload as Parameters<typeof handleEditMessage>[0],
    ),
  },
}, pluginModeRuntime)
// Each error source feeds the toast service via watch; the service handles
// auto-expiry (8s for errors) and de-duplication, so nothing stays pinned.
watch(loadError, (value) => {
  // The chat startup screen owns this error and includes its own feedback action.
  const inline = mobileChatListOpen.value && !coreProjectGroups.value.length
    && (!startupLoad.value.projects || !startupLoad.value.sessions)
  if (value && !inline) connectionErrorToastGate.report(value, 8000)
})
watch(composerErrorText, (value) => { if (value) connectionErrorToastGate.report(value, 8000) })
watch(() => approvalController.lastError.value, (value) => { if (value) connectionErrorToastGate.report(value, 8000) })
watch(goalError, (value) => { if (value) connectionErrorToastGate.report(value, 8000) })

const queuedInputs = workbench.queuedInputs
const editingQueuedInputId = queueController.editingId
const queuedInputDraft = queueController.draft
const canGuideQueuedInput = queueController.canGuide

async function handleQueuedInputEdit(item: CoreQueuedInput): Promise<void> {
  if (composerText.value.trim() || pendingAttachments.value.length > 0) {
    await queueController.beginEdit(item)
    return
  }

  // Move the queued item out before placing it in the composer, so a normal
  // send creates exactly one fresh queue entry instead of duplicating it.
  if (!await queueController.remove(item)) {
    await queueController.beginEdit(item)
    return
  }

  const existingText = composerText.value
  composerText.value = existingText.trim()
    ? `${item.text}\n${existingText}`
    : item.text
  focusComposer(composerText.value.length)
}

/**
 * 启动阶段的读取都可能撞上「通道还没就绪」。
 *
 * user:“类似的时序问题不要再犯，检查”+(以前每处都是失败一次就把状态清成空、永不重试，
 * 于是远程模式下界面永远显示「暂无可用模型」「还没有项目」。统一在这里退避重试：
 * 一次失败只代表这一刻还没准备好，不代表没有数据)。
 */
async function withRetry<T>(run: () => Promise<T>, attempts = 4): Promise<T> {
  let lastError: unknown
  for (let index = 0; index < attempts; index += 1) {
    try {
      return await run()
    } catch (error) {
      lastError = error
      await new Promise((resolve) => window.setTimeout(resolve, 700 * (index + 1)))
    }
  }
  throw lastError
}

/**
 * 启动数据补齐：重试排完还没到的，不把「暂时没有」当成「永远没有」。
 *
 * user:“类似的时序问题不要再犯，检查”+(远程模式下通道就绪比界面挂载晚，退避重试也
 * 可能全部落空；那时界面就永远空着，用户只能重开应用。这里给每块没读到的数据排一份
 * 后台补齐计划：间隔越来越长，读到就不再碰；回到前台再给一次机会)。
 */
const STARTUP_RECONCILE_DELAYS = [1500, 3000, 5000, 8000, 13_000, 21_000]
let startupReconcileTimer: ReturnType<typeof setTimeout> | null = null
let startupReconcileAttempt = 0
let startupReconcileRunning = false

type StartupSlice = keyof typeof startupLoad.value

function pendingStartupLoads(): StartupSlice[] {
  return (Object.keys(startupLoad.value) as StartupSlice[])
    .filter((key) => !startupLoad.value[key])
}

function scheduleStartupReconcile(immediate = false): void {
  if (startupReconcileRunning) return
  if (pendingStartupLoads().length === 0) return
  if (startupReconcileTimer !== null) return
  if (!immediate && startupReconcileAttempt >= STARTUP_RECONCILE_DELAYS.length) return
  const delay = immediate ? 0 : STARTUP_RECONCILE_DELAYS[startupReconcileAttempt]
  if (!immediate) startupReconcileAttempt += 1
  startupReconcileTimer = window.setTimeout(() => {
    startupReconcileTimer = null
    void reconcileStartupData()
  }, delay)
}

async function reconcileStartupData(): Promise<void> {
  if (startupReconcileRunning) return
  const pending = pendingStartupLoads()
  if (pending.length === 0) return
  startupReconcileRunning = true
  try {
    // 每块只试一次：节奏由上面的计划控制，不让一次补齐变成一串串行等待。
    await Promise.allSettled(pending.map((key) => {
      if (key === 'projects') return withRetry(refreshProjects, 1)
      if (key === 'sessions') return withRetry(refreshSessions, 1)
      if (key === 'models') return withRetry(loadModelOptions, 1)
      if (key === 'modelGroups') return withRetry(loadModelGroups, 1)
      if (key === 'permission') return withRetry(loadPermissionMode, 1)
      return withRetry(refreshPluginModes, 1)
    }))
    if (startupLoad.value.projects && startupLoad.value.sessions) loadError.value = null
    // 首屏读到空才没选会话；数据后面才到时补选一次，界面不能停在空会话上。
    if (!activeSessionId.value && !selectedProjectId.value) {
      if (protagonistSession.value ?? coreSessions.value[0]) await selectSession((protagonistSession.value ?? coreSessions.value[0])!.id)
      else if (ordinaryProjects.value[0]) selectedProjectId.value = ordinaryProjects.value[0].id
    }
  } finally {
    startupReconcileRunning = false
  }
  scheduleStartupReconcile()
}

function retryMobileStartup(): void {
  if (appRuntime.platform === 'mobile' && !appRuntime.capabilities.remote) {
    // A deliberate retry resets the startup gate and joins the native owner's attempt.
    window.location.reload()
    return
  }
  void loadInitialData()
}
async function loadInitialData() {
  try {
    loadError.value = null
    // The project list is what the start screen is built from; a failure in model
    // discovery or theme preferences must not leave it empty. On a phone that was
    // exactly the symptom: a 200 with a full list, and a screen saying there is none.
    await withRetry(refreshProjects).catch((error) => setLoadError(
      error instanceof Error ? error.message : String(error),
    ))
    // 每一步各自重试，一步失败不再把后面几步一起带下去。
    await Promise.allSettled([
      withRetry(loadModelOptions),
      withRetry(loadModelGroups),
      loadModelCatalogPreference(),
      withRetry(loadPermissionMode),
      withRetry(refreshSessions).catch((error) => setLoadError(error instanceof Error ? error.message : String(error))),
    ])
    await withRetry(refreshPluginModes).catch(() => undefined)
    if (protagonistSession.value ?? coreSessions.value[0]) {
      await selectSession((protagonistSession.value ?? coreSessions.value[0])!.id)
    } else if (ordinaryProjects.value[0]) {
      selectedProjectId.value = ordinaryProjects.value[0].id
    }
    // 还有没读到的：排后台补齐，让「暂时没有」有机会变成「读到了」。
    scheduleStartupReconcile()
  } catch (error) {
    setLoadError(error instanceof Error ? error.message : String(error))
  }
}

async function refreshProjects() {
  projects.value = await projectClient.list()
  startupLoad.value.projects = true
}

function handleProjectsSynced(): void {
  void refreshProjects()
  void sidebarOrderSync.refresh()
}

async function refreshSessions() {
  const loaded = (await requestJson<RawSession[]>('/sessions')).map(toSession)
  // The server session list is authoritative here. The workbench watches the
  // active snapshot and applies live status changes separately, so a delayed
  // refresh cannot freeze the sidebar at the status seen during turn/start.
  sessions.value = loaded
  startupLoad.value.sessions = true
}

function openProjectCreate() {
  projectCreateError.value = ''
  showProjectCreate.value = true
}

function closeProjectCreate() {
  if (projectCreateLoading.value) return
  projectCreateError.value = ''
  showProjectCreate.value = false
}

async function createProject(payload: CoreProjectCreatePayload) {
  projectCreateLoading.value = true
  projectCreateError.value = ''
  let createdSessionId: string | undefined
  try {
    // user:“该修就修”+(已保存的项目先关闭创建表单，会话连接失败时只重试打开。)
    const created = await projectWorkspace.createProject(payload, { openSession: false })
    selectedProjectId.value = created.project.id
    rememberRecentProject(created.project)
    showProjectCreate.value = false
    createdSessionId = created.session.id
  } catch (error) {
    projectCreateError.value = messageFromError(error)
  } finally {
    projectCreateLoading.value = false
  }
  if (createdSessionId) await openCreatedProjectSession(createdSessionId)
}

async function openCreatedProjectSession(sessionId: string) {
  const previousSessionId = activeSessionId.value
  try {
    showAgentForSession()
    await selectSession(sessionId)
  } catch (error) {
    if (activeSessionId.value === sessionId) {
      activeSessionId.value = previousSessionId
      if (previousSessionId && previousSessionId !== sessionId) {
        void selectSession(previousSessionId).catch(cause => setLoadError(messageFromError(cause)))
      }
    }
    showToast('error', t('无法打开会话：{0}', { 0: messageFromError(error) }), 8000)
  }
}

async function createProjectSession(projectId: string) {
  try {
    const session = await projectWorkspace.createProjectSession(projectId, { openSession: false })
    if (session) await openCreatedProjectSession(session.id)
  } catch (error) {
    composerErrorText.value = messageFromError(error)
  }
}

function openProjectActions(projectId: string) {
  requestSettingsNavigation(() => {
    const project = projects.value.find((item) => item.id === projectId)
    if (!project) return
    selectedProjectId.value = project.id
    projectNameDraft.value = project.name
    projectActionError.value = ''
    projectSettingsSection.value = 'project'
    fullAreaView.value = 'project'
    // Load AGENTS.md content for the in-place editor inside project settings.
    void loadAgentsForProject(project.id)
  })
}

function openProjectRename(projectId: string): void {
  openProjectActions(projectId)
  void nextTick(() => {
    const input = document.querySelector<HTMLInputElement>('[data-project-name-input]')
    input?.focus()
    input?.select()
  })
}

async function createStartPageSession(): Promise<void> {
  const project = projects.value.find((item) => item.id === selectedProjectId.value)
    || ordinaryProjects.value[0]
  if (!project) return
  selectedProjectId.value = project.id
  rememberRecentProject(project)
  await createProjectSession(project.id)
}

async function openRecentProject(projectId: string): Promise<void> {
  const project = projects.value.find((item) => item.id === projectId)
  if (!project) return
  selectedProjectId.value = project.id
  rememberRecentProject(project)
  const session = coreSessions.value
    .filter((item) => item.metadata?.work_root === project.workRoot)
    .sort((left, right) => String(right.updatedAt || right.createdAt).localeCompare(String(left.updatedAt || left.createdAt)))[0]
  if (session) {
    await openCreatedProjectSession(session.id)
  } else {
    await createProjectSession(project.id)
  }
}

async function openProject(projectId: string): Promise<void> {
  await Promise.all([refreshProjects(), refreshSessions()])
  await openRecentProject(projectId)
}

async function selectRegisteredProject(projectId: string): Promise<void> {
  showProjectPicker.value = false
  await openRecentProject(projectId)
}

async function loadAgentsForProject(projectId: string) {
  agentsLoading.value = true
  agentsError.value = ''
  try {
    const agents = await projectWorkspace.readAgents(projectId)
    agentsProjectId.value = projectId
    agentsContent.value = agents.content
  } catch (error) {
    agentsError.value = messageFromError(error)
  } finally {
    agentsLoading.value = false
  }
}

async function renameProject(nameFromEditor?: string) {
  const project = selectedProject.value
  if (nameFromEditor !== undefined) projectNameDraft.value = nameFromEditor
  const name = projectNameDraft.value.trim()
  if (!project || !name || projectActionLoading.value) return false
  if (name === project.name) {
    projectNameDraft.value = project.name
    return true
  }
  projectActionLoading.value = true
  projectActionError.value = ''
  try {
    const updated = await projectWorkspace.renameProject(project.id, name)
    projectNameDraft.value = updated.name
    return true
  } catch (error) {
    projectActionError.value = messageFromError(error)
    return false
  } finally {
    projectActionLoading.value = false
  }
}

function deleteProject(projectId: string, revision?: number, name?: string) {
  if (projectActionLoading.value) return
  if (!isProjectRevision(revision)) {
    showToast('error', t('未取得项目版本，无法删除。请刷新项目列表；若仍缺失，请更新项目服务。'))
    void refreshProjects().catch(() => {})
    return
  }
  askConfirm({
    get title() { return t("删除项目及会话记录？") },
    detail: name,
    // Do not refresh here: the revision being confirmed is the one on the card.
    action: () => performDeleteProject(projectId, revision),
  })
}

async function performDeleteProject(projectId: string, expectedRevision: number) {
  if (projectActionLoading.value) return
  projectActionLoading.value = true
  projectActionError.value = ''
  try {
    const deleted = await projectWorkspace.deleteProject(projectId, expectedRevision)
    if (!deleted) {
      showToast('error', t('项目已不在当前列表，没有删除。'))
      return
    }
    for (const sessionId of deleted.deletedSessionIds) discardComposerAttachments(sessionId)
    if (selectedProjectId.value === projectId) selectedProjectId.value = null
    if (agentsProjectId.value === projectId) { agentsProjectId.value = null; agentsContent.value = '' }
    if (fullAreaView.value === 'project') closeFullArea()
    if (deleted.wasActive) {
      workbench.disconnect()
      liveComposerController.resetForThreadChange()
      activeSessionId.value = null
      if (protagonistSession.value ?? coreSessions.value[0]) await selectSession((protagonistSession.value ?? coreSessions.value[0])!.id)
    }
  } catch (error) {
    if (error instanceof CoreProjectHttpError && error.status === 409) {
      const changed = t('项目已变化，没有删除。请重新选择后再确认。')
      projectActionError.value = changed
      showToast('error', changed)
      const [projectsRefresh] = await Promise.allSettled([refreshProjects(), refreshSessions()])
      if (projectsRefresh.status === 'rejected') {
        const notRefreshed = t('项目未删除，列表暂未刷新。请刷新后重新选择。')
        projectActionError.value = notRefreshed
        showToast('error', notRefreshed)
      }
    } else {
      projectActionError.value = messageFromError(error)
      showToast('error', projectActionError.value)
    }
  } finally {
    projectActionLoading.value = false
  }
}

function closeProjectSettings() {
  if (fullAreaView.value === 'project') closeFullArea()
}

async function refreshAgentsContent() {
  const projectId = agentsProjectId.value || selectedProjectId.value
  if (!projectId) return
  await loadAgentsForProject(projectId)
}

async function saveAgents(content: string) {
  const projectId = agentsProjectId.value
  if (!projectId) return false
  agentsSaving.value = true
  agentsError.value = ''
  try {
    const agents = await projectWorkspace.writeAgents(projectId, content)
    agentsContent.value = agents.content
    setRuntimeStatus(t("AGENTS.md 已保存"))
    return true
  } catch (error) {
    agentsError.value = messageFromError(error)
    return false
  } finally {
    agentsSaving.value = false
  }
}

async function renameSession(sessionId: string, title: string) {
  if (isProtagonistSession(sessionId)) return
  const updated = toSession(await requestJson<RawSession>(`/sessions/${encodeURIComponent(sessionId)}`, {
    method: 'PATCH',
    body: { title },
  }))
  sessions.value = sessions.value.map((session) => session.id === sessionId ? updated : session)
}

async function updateProjectVisual(iconKey: CoreProjectIconKey, colorKey: CoreProjectColorKey) {
  const project = selectedProject.value
  if (!project || projectActionLoading.value) return
  if (project.iconKey === iconKey && project.colorKey === colorKey) return
  projectActionLoading.value = true
  projectActionError.value = ''
  try {
    await projectWorkspace.updateProject(project.id, {
      icon_key: iconKey,
      color_key: colorKey,
    })
  } catch (error) {
    projectActionError.value = messageFromError(error)
  } finally {
    projectActionLoading.value = false
  }
}

async function renameSessionFromSidebar(sessionId: string, title: string): Promise<void> {
  try {
    await renameSession(sessionId, title)
    setRuntimeStatus(t("会话已重命名"))
  } catch (error) {
    composerErrorText.value = messageFromError(error)
  }
}

async function renameActiveSession(title: string) {
  if (!activeSessionId.value) return
  await renameSession(activeSessionId.value, title)
}

function sessionExportExtension(format: SessionExportFormat): SessionExportExtension {
  if (format === 'markdown') return 'md'
  if (format === 'handoff') return 'json'
  return format
}

function exportFileStem(title: string, sessionId: string): string {
  const fallback = `Session-${sessionId.slice(0, 8)}`
  const clean = title
    .trim()
    .replace(/[<>:"/\\|?*\u0000-\u001F]/g, '_')
    .replace(/[. ]+$/g, '')
    .slice(0, 80)
  return clean && clean !== '.' && clean !== '..' ? clean : fallback
}

function localDateStamp(date = new Date()): string {
  const pad = (value: number) => String(value).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

const activeSessionExports = new Set<string>()

async function exportSession(sessionId: string, format: SessionExportFormat): Promise<void> {
  const exportKey = `${sessionId}:${format}`
  if (activeSessionExports.has(exportKey)) {
    if (format === 'zip') setRuntimeStatus(t("完整归档正在准备中，请稍候。"))
    return
  }
  activeSessionExports.add(exportKey)
  const session = sessions.value.find((item) => item.id === sessionId)
  const title = session?.title || `Session ${sessionId.slice(0, 8)}`
  const mode = format === 'zip' ? 'full' : format === 'handoff' ? 'handoff' : 'transcript'
  const outputFormat = format === 'zip' ? 'zip' : format === 'handoff' ? 'json' : format
  const extension = sessionExportExtension(format)
  const suffix = format === 'handoff' ? '-handoff' : ''
  const filename = `${exportFileStem(title, sessionId)}-${localDateStamp()}${suffix}.${extension}`

  try {
    if (format === 'zip' && appRuntime.capabilities.sessionExports?.saveFullArchive) {
      setRuntimeStatus(t("请选择完整归档的保存位置…"))
      const savedPath = await appRuntime.capabilities.sessionExports.saveFullArchive(sessionId, filename)
      if (savedPath) {
        setRuntimeStatus(t("完整归档已保存：{0}", { 0: savedPath }), 10_000)
      } else {
        setRuntimeStatus(t("已取消完整归档导出。"))
      }
      return
    }

    if (format === 'zip') setRuntimeStatus(t("正在准备完整归档，请稍候…"))
    const response = await appRuntime.request({
      kind: 'http',
      method: 'POST',
      path: `/sessions/${encodeURIComponent(sessionId)}/export`,
      headers: { 'Content-Type': 'application/json' },
      body: new TextEncoder().encode(JSON.stringify({ mode, format: outputFormat })),
      timeoutMs: format === 'zip' ? 120_000 : undefined,
    })
    if (response.status < 200 || response.status >= 300) {
      const errorText = new TextDecoder().decode(response.body)
      throw new Error(errorText || t("导出失败（{0}）", { 0: response.status }))
    }

    const blob = new Blob([Uint8Array.from(response.body)], {
      type: response.headers['content-type'] || 'application/octet-stream',
    })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    link.style.display = 'none'
    document.body.appendChild(link)
    link.click()
    link.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 0)
    setRuntimeStatus(t("已导出：{0}", { 0: filename }))
  } catch (error) {
    const message = messageFromError(error)
    composerErrorText.value = format === 'zip' ? t("完整归档导出失败：{0}", { 0: message }) : message
  } finally {
    activeSessionExports.delete(exportKey)
  }
}

function deleteSession(sessionId: string) {
  if (isProtagonistSession(sessionId)) return
  const session = sessions.value.find((item) => item.id === sessionId)
  const title = session?.title || `Session ${sessionId.slice(0, 8)}`
  askConfirm({
    get title() { return t("删除会话及历史？") },
    detail: title,
    action: () => performDeleteSession(sessionId),
  })
}

async function performDeleteSession(sessionId: string) {
  try {
    await requestJson(`/sessions/${encodeURIComponent(sessionId)}`, { method: 'DELETE' })
  } catch (error) {
    composerErrorText.value = error instanceof Error ? error.message : String(error)
    return
  }
  const deletedActiveSession = activeSessionId.value === sessionId
  if (deletedActiveSession) {
    workbench.disconnect()
    liveComposerController.resetForThreadChange()
    activeSessionId.value = null
  }
  discardComposerAttachments(sessionId)
  await refreshSessions()
  if (deletedActiveSession && coreSessions.value[0]) await selectSession(coreSessions.value[0].id)
}

async function selectSession(id: string) {
  const session = sessions.value.find((item) => item.id === id)
  historyLoadingSessionId.value = id
  activeSessionId.value = id
  if (!isInternalSession(session)) {
    const workRoot = session?.metadata?.work_root
    const project = typeof workRoot === 'string'
      ? projects.value.find((item) => item.workRoot === workRoot)
      : undefined
    if (project && !isProtagonistProject(project.id)) {
      selectedProjectId.value = project.id
      rememberRecentProject(project)
    }
  }
  restoreSessionComposer(id)
  // Park the outgoing session's unsent attachments and restore this one's.
  setAttachmentSession(id)
  liveComposerController.resetForThreadChange()
  composerErrorText.value = ''
  setRuntimeStatus('', 0)
  threadScroll.reset() // invalidate in-flight scrolls from the previous session
  try {
    await connectLive(id)
  } finally {
    if (historyLoadingSessionId.value === id) historyLoadingSessionId.value = null
  }
  const sessionMetadataReady = Promise.all([
    liveComposerController.loadCommandCatalog(id),
    refreshGoal(id, true),
  ])
  await Promise.all([
    sessionMetadataReady,
    threadScroll.scrollToBottom(true),
  ])
  if (activeSessionId.value === id && referenceSpans(composerText.value).some(span =>
    span.path.startsWith('pending://') && !pendingAttachments.value.some(item => item.path === span.path))) {
    composerErrorText.value = t('处理失败，可移除后重新添加')
  }
}

// ── 全局搜索跳转（SearchShell 会话命中 → 打开会话 + 消息锚点定位）──
async function jumpToSearchedMessage(sessionId: string, messageId: string): Promise<void> {
  showAgentForSession()
  if (activeSessionId.value !== sessionId) {
    await selectSession(sessionId)
  }
  await locateMessage(messageId)
}

/** Study entities share the global SearchShell. The Study mode owns only the
 * entity-specific resolution after the host has switched modes. */
async function jumpToStudySearchHit(hit: StudySearchHit): Promise<void> {
  if (hit.session_id && hit.message_id) {
    await jumpToSearchedMessage(hit.session_id, hit.message_id)
    return
  }
  const mode = appModes.value.find(candidate => candidate.pluginId === 'study')
  if (!mode) return
  showAgentForSession()
  await selectAppMode(mode)
  await nextTick()
  window.dispatchEvent(new CustomEvent('lamtools:study-search-hit', { detail: hit }))
}

function isStudyOwnedSessionId(sessionId: string): boolean {
  if (sessionId === 'study:main') return true
  const session = sessions.value.find(item => item.id === sessionId)
  return session?.metadata?.owner_plugin === 'study'
}

async function jumpToStudyMark(anchor: MarkAnchor): Promise<void> {
  if (anchor.session_id && isStudyOwnedSessionId(anchor.session_id)) {
    const mode = appModes.value.find(m => m.pluginId === 'study')
    if (!mode) throw new Error(t("Study 未启用"))
    await selectAppMode(mode)
    await nextTick()
    selectionEvents.dispatchEvent(new Event('study-chat'))
  } else if (anchor.session_id) {
    await selectAppMode(coreAppMode)
  }
  if (anchor.session_id && anchor.source_type === 'message') {
    await jumpToSearchedMessage(anchor.session_id, anchor.document_id)
  }
}

function locateScrollBehavior(): ScrollBehavior {
  return typeof window !== 'undefined'
    && typeof window.matchMedia === 'function'
    && window.matchMedia('(prefers-reduced-motion: reduce)').matches
    ? 'auto'
    : 'smooth'
}

function highlightLocatedMessage(el: HTMLElement): void {
  el.scrollIntoView({ block: 'center', behavior: locateScrollBehavior() })
  el.classList.add('rag-hit-highlight')
  window.setTimeout(() => el.classList.remove('rag-hit-highlight'), 2600)
}

/** 定位消息：先问后端这条消息在哪个窗口（一次请求），窗口未含才退回逐页加载。
 *  命中 → scrollIntoView 居中 + 高亮渐隐（2.6s）。找不到给出提示。 */
async function locateMessage(messageId: string): Promise<void> {
  const selector = `[data-message-id="${CSS.escape(messageId)}"]`
  const visible = document.querySelector<HTMLElement>(selector)
  if (visible) {
    highlightLocatedMessage(visible)
    return
  }
  // user:“高效搜索跳转：根据消息索引直接定位目标窗口，避免循环扩大历史窗口”
  // 逐页向后翻是 O(页数) 次往返；后端能按消息序号直接给出目标窗口，一次就够。
  const threadId = activeSessionId.value
  if (threadId) {
    try {
      if (await loadHistoryAround(threadId, messageId)) {
        await nextTick()
        await afterHistoryLayoutFrame()
        const located = document.querySelector<HTMLElement>(selector)
        if (located) {
          highlightLocatedMessage(located)
          // 跳转窗口与当前最新窗口之间可能仍有未加载的一段，如实提示，
          // 不把两段历史悄悄拼在一起。
          if (hasMoreHistory.value) {
            showToast('notice', t("已定位到目标消息，上滑可继续加载中间的历史"), 4000)
          }
          return
        }
      }
    } catch (error) {
      setLoadError(messageFromError(error))
    }
    if (activeSessionId.value !== threadId) return
  }
  for (let attempt = 0; attempt < 60; attempt += 1) {
    const el = document.querySelector<HTMLElement>(selector)
    if (el) {
      highlightLocatedMessage(el)
      return
    }
    if (hasMoreHistory.value) {
      await loadMoreHistory()
      await nextTick()
      await new Promise((resolve) => setTimeout(resolve, 150))
      continue
    }
    break
  }
  showToast('error', t("未找到该消息（可能已被删除或属于子会话）"), 5000)
}

// user:“架构调整，输入框的信息作为‘输入参数组’按会话持久化保存包括模式权限模型思考”
// +(每个会话记住自己的一组输入参数：切换会话时整组恢复，并且恢复过程不回写，
// 避免把刚切走的会话参数盖到新会话上)。
function restoreSessionComposer(id: string) {
  const session = sessions.value.find((item) => item.id === id)
  if (isPluginOwnedSession(session)) return
  const controls = readSessionComposerControls(session?.metadata || {}, {
    defaultPermissionPreset: defaultPermissionPreset.value,
    availableModelIds: availableModels.value.map((model) => model.id),
  })
  // Sunday has no selectable mode; preserve the last ordinary-session selection.
  if (isProtagonistSession(id)) delete controls.activeMode
  executionControls.restoreControls(controls)
  // user:“读入 mode:'auto' 的会话 → 显示工作、且持久化被改为 work”+(上面已经把界面
  // 切成工作，这里把会话存档也改成工作：不然这条会话下一轮仍按智能模式派工)。
  void migrateHiddenSessionRunMode(id)
}

// user:“全做”+(回退结束只重选原来仍在查看的会话，不能打断用户后来选中的会话)。
async function refreshAfterRollback(sessionId: string) {
  await refreshSessions()
  if (activeSessionId.value === sessionId) await selectSession(sessionId)
}

const forkRequests = new Map<string, { id: string; pending: boolean }>()
async function handleForkMessage(payload: { turnId: string; content: string }) {
  const sessionId = activeSessionId.value
  if (!sessionId) {
    composerErrorText.value = t("当前没有可分叉的会话")
    return
  }
  if (rollbackActiveTurn.value) {
    composerErrorText.value = t("任务运行中，请先停止任务再分叉")
    return
  }
  // user:“全做”+(重复触发合并为一次分叉，重试沿用同一编号)。
  const key = JSON.stringify([sessionId, payload.turnId])
  const request = forkRequests.get(key) ?? { id: crypto.randomUUID(), pending: false }
  if (request.pending) return
  request.pending = true
  forkRequests.set(key, request)
  try {
    const result = await requestConfigOperation('session.fork', {
      session_id: sessionId,
      turn_id: payload.turnId,
      client_request_id: request.id,
    })
    const forkedSessionId = String(result?.session_id || '')
    await refreshSessions()
    if (forkedSessionId && activeSessionId.value === sessionId) await selectSession(forkedSessionId)
    forkRequests.delete(key)
    showToast('notice', t("已从此处创建分叉会话；仅复制对话历史，未复制工作区或运行时状态。"))
  } catch (error) {
    if (activeSessionId.value === sessionId) composerErrorText.value = error instanceof Error ? error.message : String(error)
  } finally {
    request.pending = false
  }
}

function handleRollbackMessage(payload: { turnId: string; content: string }) {
  const sessionId = activeSessionId.value
  if (!sessionId) {
    composerErrorText.value = t("当前没有可回退的会话")
    return
  }
  if (rollbackActiveTurn.value) {
    composerErrorText.value = t("任务运行中，请先停止任务再回退")
    return
  }
  // 用应用内确认框，不用系统弹窗：原生 confirm 会顶着 "127.0.0.1:5173 显示"
  // 这样的地址标题，且观感与应用无关。
  askConfirm({ get title() { return t("撤回") }, action: () => rollbackTurn(sessionId, payload.turnId) })
}

async function rollbackTurn(sessionId: string, turnId: string): Promise<void> {
  try {
    await requestConfigOperation('session.rollback', {
      session_id: sessionId,
      turn_id: turnId,
    })
    await refreshAfterRollback(sessionId)
    showToast('notice', t("已删除此轮及之后的对话；文件与成果保持不变。"))
  } catch (error) {
    if (activeSessionId.value === sessionId) composerErrorText.value = error instanceof Error ? error.message : String(error)
  }
}

async function handleEditMessage(payload: CoreMessageEditRequest): Promise<void> {
  let accepted = false
  try {
    const sessionId = activeSessionId.value
    if (!sessionId) {
      composerErrorText.value = t("当前没有可编辑的会话")
      return
    }
    if (rollbackActiveTurn.value) {
      composerErrorText.value = t("任务运行中，请先停止任务再编辑")
      return
    }
    if (!payload.turnId) {
      composerErrorText.value = t("这条消息没有可用的回合")
      return
    }
    if (!payload.basis || payload.basis.threadId !== sessionId) {
      composerErrorText.value = t('会话已切换，请重新操作')
      return
    }
    // user:“全做”+(直接提交原会话、原回合和已上传附件，保留用户另外写的草稿和附件)。
    if (liveComposerController.submitting.value) {
      composerErrorText.value = t('已有一条消息正在提交，请稍后再试')
      return
    }
    const result = await liveComposerController.replaceMessage({
      threadId: sessionId,
      turnId: payload.turnId,
      expectedRevision: payload.basis.revision,
      text: payload.content,
      attachments: (payload.attachments ?? []).filter(item => !item.id.startsWith('path:')).map(item => ({
        type: 'attachment', attachment_id: item.id, path: item.path, filename: item.filename,
        mime_type: item.mime_type, preview_type: item.preview_type, size: item.size,
      })),
    })
    accepted = result?.status === 'started' && result.ok
  } finally {
    payload.onSettled?.(accepted)
  }
}

async function connectLive(threadId: string) {
  // Persisted transcript first, live attach in the background: a session whose
  // turn is still open (or a long thread whose snapshot is slow to assemble)
  // must not hold the visible thread blank until the resume signal answers.
  //
  // user:“类似的时序问题不要再犯，检查”+(第一次打开撞上通道还没就绪，会话就永远空着，
  // 只有切走再切回来才有内容。这里失败重试几次，别让一次时序失败变成空白记录)。
  await withRetry(() => workbench.connect(threadId, { attachInBackground: true }), 3)
}

/**
 * Composer decision panel → the same payload shape the in-thread card emits, so
 * both surfaces share one decision channel (nothing new on the wire).
 */
async function handleQuestionSubmit(payload: {
  partId: string
  groupId: string
  text: string
  answers: Record<string, string>
}) {
  // user:“Question UI 回答…恢复会话执行”+(组内一次性提交：拼成一条普通用户
  // 消息发出，已确认的答案随消息正文一起交给模型。)
  if (!payload.text.trim()) return
  await approvalController.submitAnswer(payload.text)
}

async function handleQuestionSkip() {
  // user:“跳过等于 done”+(跳过不是本地收起：交给恢复请求，后端关组并继续这一回合。)
  await liveComposerController.skipQuestions()
}

async function handlePendingDecisionSelect(payload: {
  partId: string
  option: { id?: string; label?: string; response?: string }
  response: string
}) {
  await approvalController.handleDecision(payload)
}

async function submitComposer() {
  composerErrorText.value = ''
  if (dictating.value && composerActionMode.value === 'send') return
  // 停止模式：composer 必为空，须在空文本守卫之前处理，否则 stop 请求永远发不出去
  if (composerActionMode.value === 'stop' || composerActionMode.value === 'resume') {
    try {
      await liveComposerController.submit({ clearComposer: false })
    } catch {
      // error handled by controller
    }
    return
  }
  if (hasBlockingFailure.value || /pending:\/\//.test(composerText.value)) return
  const text = composerText.value.trim()
  const attachmentOnly = activePluginMode.value
    ? readPluginSurface(activePluginSurface.value?.allowAttachmentOnlySubmit, false)
    : true
  if (!text && !(attachmentOnly && pendingAttachments.value.length)) return

  try {
    await liveComposerController.submit({ clearComposer: true })
  } catch {
    // error handled by controller
  }
}


let attachmentSelection: ReferenceSelection | null = null
function rememberAttachmentSelection() {
  const editor = composerTextareaEl.value
  attachmentSelection = editor?.hasFocus() ? { start: editor.selectionStart, end: editor.selectionEnd } : null
}
const composerReferenceSuggestions = ref<{ name: string; path: string; description?: string; context?: boolean }[]>([])
let referenceSuggestionGeneration = 0
async function loadComposerReferenceSuggestions(trigger: string, query: string) {
  const generation = ++referenceSuggestionGeneration
  const project = activeProject.value
  if (trigger === '#') {
    composerReferenceSuggestions.value = project ? [{ name: project.name, path: project.workRoot, description: '当前项目', context: true }] : []
    return
  }
  if (!project) { composerReferenceSuggestions.value = []; return }
  try {
    const response = await appRuntime.request({ kind: 'http', method: 'GET', path: `/projects/${encodeURIComponent(project.id)}/references?q=${encodeURIComponent(query)}` })
    if (generation !== referenceSuggestionGeneration) return
    if (response.status !== 200) throw new Error('reference search failed')
    composerReferenceSuggestions.value = JSON.parse(new TextDecoder().decode(response.body)).items
  } catch { if (generation === referenceSuggestionGeneration) composerReferenceSuggestions.value = [] }
}
const composerPreview = ref<InstanceType<typeof ReferenceItems> | null>(null)
function previewComposerPath(path: string) { composerPreview.value?.previewPath(path) }
// user:“还有输入框内，也需要显示”+(输入框上方的附件组件：预览、移除与重试都作用于
// 同一条待发附件；移除时同步删掉文本里的图标占位)。
function previewComposerAttachment(id: string) {
  const item = pendingAttachments.value.find(entry => entry.id === id)
  if (!item || item.status === 'uploading' || !item.path || item.path.startsWith('pending://')) return
  previewComposerPath(item.path)
}
function removeComposerAttachment(id: string) {
  const item = pendingAttachments.value.find(entry => entry.id === id)
  if (item?.path) {
    if (activeSessionId.value) forgetFailedReference(activeSessionId.value, item.path)
    const update = replaceReference(composerText.value, item.path, '')
    if (update.replaced) {
      composerText.value = update.text
      return
    }
  }
  removeAttachment(id)
}
function retryComposerAttachment(id: string) {
  const item = pendingAttachments.value.find(entry => entry.id === id)
  if (item?.path) retryComposerReference(item.path)
}
function retryComposerReference(path: string) {
  const sessionId = activeSessionId.value
  if (!sessionId) return
  const source = failedReferenceSources.get(sessionId)?.get(path)
  const span = referenceSpans(composerText.value).find(s => s.path === path)
  if (!span) return
  if (!source) {
    if (path.startsWith('pending://')) composerErrorText.value = t('处理失败，可移除后重新添加')
    return
  }
  attachmentSelection = { start: span.from, end: span.to }
  const failed = pendingAttachments.value.find(a => a.path === path)
  if (failed) removeAttachment(failed.id)
  forgetFailedReference(sessionId, path)
  void uploadFiles([source])
}
async function registerComposerReference(path: string) {
  const sessionId = activeSessionId.value
  if (!sessionId) return
  const id = `processing:${crypto.randomUUID()}`
  addProcessing(id, path.split(/[\\/]/).pop() || path, path)
  try {
    const query = activeProjectId.value ? `?project_id=${encodeURIComponent(activeProjectId.value)}` : ''
    const response = await appRuntime.request({ kind: 'http', method: 'POST', path: `/sessions/${encodeURIComponent(sessionId)}/attachments/reference${query}`, headers: { 'Content-Type': 'application/json' }, body: new TextEncoder().encode(JSON.stringify({ path })) })
    if (response.status < 200 || response.status >= 300) throw new Error('文件引用登记失败')
    const record = JSON.parse(new TextDecoder().decode(response.body)) as CoreAttachment
    if (!hasAttachment(id, sessionId)) return
    const draft = activeSessionId.value === sessionId ? composerText.value : readComposerDraft(resolveComposerDraftStorage(), sessionId)
    removeAttachment(id, sessionId)
    if (referenceSpans(draft).some(s => s.path === path)) addUploaded(record, sessionId)
  } catch (error) {
    if (hasAttachment(id, sessionId)) {
      markFailed(id, path.split(/[\\/]/).pop() || path, messageFromError(error), sessionId)
      rememberFailedReference(sessionId, path, { path, name: path.split(/[\\/]/).pop() || path })
    }
  }
}

function revealComposerPath(path: string) {
  void appRuntime.request({ kind: 'http', method: 'POST', path: '/files/open-reference', headers: { 'Content-Type': 'application/json' }, body: new TextEncoder().encode(JSON.stringify({ path, reveal: true })) })
}

async function uploadFiles(files: FileList | (File | { path: string; name: string })[]) {
  const ownerPeer = appRuntime.capabilities.remote?.peer || ''
  const sessionId = activeSessionId.value
  if (!sessionId) {
    composerErrorText.value = t("请先选择会话")
    return
  }
  const projectId = activeProjectId.value
  const values = Array.from(files as ArrayLike<File | { path: string; name: string }>)
  const slots = values.map(file => ({ file, id: `processing:${crypto.randomUUID()}`, path: `pending://${crypto.randomUUID()}/${file.name}` }))
  const editor = composerTextareaEl.value
  const selection = attachmentSelection || (editor?.hasFocus() ? { start: editor.selectionStart, end: editor.selectionEnd } : null)
  attachmentSelection = null
  const inserted = insertReferences(composerText.value, slots.map(s => s.path), selection)
  composerText.value = inserted.text
  composerCursor.value = inserted.cursor
  for (const slot of slots) addProcessing(slot.id, slot.file.name, slot.path)
  await nextTick()
  composerTextareaEl.value?.setSelectionRange(inserted.cursor, inserted.cursor)
  composerTextareaEl.value?.focus()
  // user:“在添加时的光标位置插入”+(先插稳定占位，再原位替换；异步完成不挪动引用)。
  const replaceSlot = (from: string, to: string): boolean => {
    if (activeSessionId.value === sessionId) {
      const update = replaceReference(composerText.value, from, to)
      composerText.value = update.text
      return update.replaced
    }
    const storage = resolveComposerDraftStorage()
    const update = replaceReference(readComposerDraft(storage, sessionId), from, to)
    writeComposerDraft(storage, sessionId, update.text)
    return update.replaced
  }
  for (const slot of slots) {
    if (!hasAttachment(slot.id, sessionId)) continue
    const file = slot.file
    try {
      const projectQuery = !activePluginMode.value && projectId ? `?project_id=${encodeURIComponent(projectId)}` : ''
      const pickedPath = (file as File & { path?: string }).path
      const transferBytes = Boolean(ownerPeer && pickedPath && isLocalPickedPath(pickedPath))
      const nativePath = transferBytes ? undefined : pickedPath
      const content = transferBytes ? await localPickedFile(pickedPath!, file.name, 46 * 1024 ** 2) : file as File
      const multipart = !nativePath ? await encodeMultipartFile(content) : null
      const target = '/sessions/' + encodeURIComponent(sessionId) + '/attachments' + (nativePath ? '/reference' : '') + projectQuery
      const response = ownerPeer
        ? await postFileMultipart(ownerPeer, target, multipart ?? {
            contentType: 'application/json', body: new TextEncoder().encode(JSON.stringify({ path: nativePath })),
          })
        : nativePath ? await postLocalFileRef(target, nativePath) : await postLocalFile(target, multipart!)
      if (response.status < 200 || response.status >= 300) throw new Error(new TextDecoder().decode(response.body) || t("上传失败"))
      const result = JSON.parse(new TextDecoder().decode(response.body)) as CoreAttachment
      if (!result.path) throw new Error('附件未返回绝对路径')
      if (!hasAttachment(slot.id, sessionId)) continue
      const stillReferenced = replaceSlot(slot.path, result.path)
      removeAttachment(slot.id, sessionId)
      if (stillReferenced) addUploaded(result, sessionId)
    } catch (error) {
      if (hasAttachment(slot.id, sessionId)) {
        rememberFailedReference(sessionId, slot.path, file)
        markFailed(slot.id, file.name, messageFromError(error), sessionId)
        if (activeSessionId.value === sessionId) composerErrorText.value = error instanceof RemoteUploadFileTooLargeError
          ? `${file.name}：${error.message}`
          : t("附件上传失败：{0}", { 0: file.name })
      }
    }
  }
}

/**
 * user:“『引用』，直接将已标注/未标注则为原图直接加入输入框，等价与复制再粘贴”+
 * (灯箱只把文件交出来；这里复用粘贴用的 `uploadFiles`——文本引用、附件托盘、
 * 上传失败提示都是同一条路径，不另写一份“往输入框塞附件”的实现)。
 */
provide(PREVIEW_COMPOSER_KEY, {
  // user:“现在本身就是存路径，可以直接把路径上传上去”+(文件与路径引用都交给同一条上传管线)。
  attach: (items) => uploadFiles(items),
  canAttach: () => Boolean(activeSessionId.value),
  // user:“分屏预览的能力应该要比灯箱更多”+(分屏里选中文档原文直接递进输入框：
  // 和用户自己粘贴一段文字等价，插在光标处，不碰附件托盘)。
  insert: (text) => {
    const editor = composerTextareaEl.value
    const selection = attachmentSelection || (editor?.hasFocus() ? { start: editor.selectionStart, end: editor.selectionEnd } : null)
    attachmentSelection = null
    const current = composerText.value
    const from = selection ? Math.max(0, Math.min(current.length, selection.start)) : current.length
    const to = selection ? Math.max(from, Math.min(current.length, selection.end)) : from
    const before = current.slice(0, from)
    const after = current.slice(to)
    const piece = `${before && !/\s$/.test(before) ? '\n' : ''}${text}${after && !/^\s/.test(after) ? '\n' : ''}`
    composerText.value = before + piece + after
    composerCursor.value = before.length + piece.length
    void nextTick().then(() => {
      composerTextareaEl.value?.focus()
      composerTextareaEl.value?.setSelectionRange(composerCursor.value, composerCursor.value)
    })
  },
})

async function chooseAttachments(source: RuntimeFileSource = 'file') {
  const picker = appRuntime.capabilities.files
  if (!picker) {
    composerErrorText.value = t("当前环境不支持附件选择")
    return
  }
  const sessionId = activeSessionId.value
  const projectId = activeProjectId.value
  const workspaceId = appRuntime.workspaceControl?.activeId.value
  const pluginMode = activePluginMode.value
  const stillHere = () => activeSessionId.value === sessionId && activeProjectId.value === projectId
    && appRuntime.workspaceControl?.activeId.value === workspaceId && activePluginMode.value === pluginMode
  const options = {
    source,
    multiple: source !== 'camera',
    accept: source === 'photos' || source === 'camera' ? 'image/*' : undefined,
  }
  try {
    if (!sessionId) throw new Error(t("请先选择会话"))
    const batch = picker.pickPathBatch ? await picker.pickPathBatch(options) : null
    const files = batch ? batch.files : picker.pickPaths
      ? (await picker.pickPaths(options))?.map(path => ({ path, name: path.split(/[\\/]/).pop() || path }))
      : await picker.pick?.(options)
    if (!stillHere()) return
    if (!batch && !picker.pickPaths && !picker.pick) throw new Error(t("当前环境没有文件选择通道"))
    if (files?.length) await uploadFiles(files)
    if (stillHere() && batch?.failed.length) {
      const samples = batch.failed.slice(0, 3).map(file => file.name + '：' + file.reason)
      const remaining = batch.failed.length - samples.length
      const details = samples.join('；') + (remaining ? t("；另有 {0} 个文件未导入", { 0: remaining }) : '')
      composerErrorText.value = t("部分附件未导入：{0}", { 0: details })
    }
  } catch (error) {
    if (!stillHere()) return
    const message = messageFromError(error)
    composerErrorText.value = message === '设备拒绝了您的请求'
      ? message
      : t("打开附件选择器失败：{0}", { 0: message })
  }
}

function handleComposerDrop(event: DragEvent) {
  if (event.dataTransfer?.files.length) void uploadFiles(event.dataTransfer.files)
}

// ── 全窗口拖拽上传：window 级 dragover 亮起遮罩，drop 统一走遮罩上传 ──
const dragActive = ref(false)

function handleWindowDragOver(event: DragEvent) {
  // 仅拦截文件拖拽；插件视图内部拖拽、文本拖选等不干预
  if (event.dataTransfer?.types.includes('Files')) {
    event.preventDefault()
    dragActive.value = true
  }
}

function handleWindowDragLeave(event: DragEvent) {
  // relatedTarget 为 null 表示已拖出窗口（子元素间移动不熄灭）
  if (!event.relatedTarget) dragActive.value = false
}

function handleWindowDrop() {
  // 兜底熄灭：drop 已由目标元素（遮罩/composer）处理上传，这里只保证遮罩收起
  dragActive.value = false
}

function handleAttachmentDrop(event: DragEvent) {
  dragActive.value = false
  const files = event.dataTransfer?.files
  if (files?.length && !auxiliaryWorkspace.routeAttachmentDrop(files)) void uploadFiles(files)
}

// ── 粘贴上传：输入框聚焦时 Ctrl+V 图片/文件 → 复用上传管线；纯文本不受影响 ──
function handleComposerPaste(event: ClipboardEvent) {
  const files: File[] = []
  const items = event.clipboardData?.items
  if (items) {
    for (const item of Array.from(items)) {
      if (item.kind === 'file') {
        const file = item.getAsFile()
        if (file) files.push(file)
      }
    }
  }
  // 兜底：items 拿不到时（个别 WebView）退回 files 列表
  if (!files.length) {
    const dropped = event.clipboardData?.files
    if (dropped?.length) files.push(...Array.from(dropped))
  }
  if (files.length) { event.preventDefault(); void uploadFiles(files) }
}

function retryPendingAttachment(id: string) {
  removeAttachment(id)
  void chooseAttachments()
}

async function previewPendingAttachment(id: string) {
  if (id.startsWith('failed:')) return
  const response = await appRuntime.request({
    kind: 'http',
    method: 'GET',
    path: `/attachments/${encodeURIComponent(id)}/preview`,
  })
  setRuntimeStatus(response.status >= 200 && response.status < 300 ? t("附件预览已读取") : t("附件预览失败"))
}

async function openPendingAttachment(id: string) {
  if (id.startsWith('failed:')) return
  const response = await appRuntime.request({
    kind: 'http',
    method: 'POST',
    path: `/attachments/${encodeURIComponent(id)}/open`,
  })
  if (response.status < 200 || response.status >= 300) setRuntimeStatus(t("打开附件失败"))
}

async function handleComposerKeydown(event: KeyboardEvent) {
  if (dictating.value && event.key === 'Enter' && !event.isComposing) { event.preventDefault(); return }
  if (hasBlockingFailure.value || /pending:\/\//.test(composerText.value)) {
    if (event.key === 'Enter' && !event.shiftKey) { event.preventDefault(); composerErrorText.value = '附件尚未准备好，请重试或移除失败的引用'; return }
  }
  updateComposerCursor()
  await liveComposerController.handleKeydown(event)
}

async function handleComposerKeyup(event: KeyboardEvent) {
  if (hasBlockingFailure.value || /pending:\/\//.test(composerText.value)) return
  updateComposerCursor()
  await liveComposerController.handleKeyup(event)
}

function handleComposerInput() {
  composerErrorText.value = ''
  resizeComposerTextarea()
  updateComposerCursor()
}

function updateComposerCursor() {
  composerCursor.value = composerTextareaEl.value?.selectionStart ?? composerText.value.length
}

type ComposerSelection = {
  start: number
  end: number
  direction: 'forward' | 'backward' | 'none'
  value: string
}

function restoreComposerSelection(selection: ComposerSelection): ComposerEditorHandle | null {
  const textarea = composerTextareaEl.value
  if (!textarea) return null
  textarea.focus({ preventScroll: true })
  textarea.setSelectionRange(selection.start, selection.end, selection.direction)
  return textarea
}

function insertDictation(text: string) {
  const textarea = composerTextareaEl.value
  if (!textarea || !dictationAvailable.value || !text.trim()) return
  // 听写插入光标处（有选区时放在其末尾）；不删除任何已有草稿。
  const at = textarea.selectionEnd
  const scope = chatVoiceScope.value
  replaceComposerSelection({ value: textarea.value, start: at, end: at, direction: 'none' }, text,
    () => chatVoiceScope.value === scope)
}

function replaceComposerSelection(selection: ComposerSelection, replacement: string, stillCurrent = () => true): void {
  if (composerText.value !== selection.value) return
  composerText.value = `${selection.value.slice(0, selection.start)}${replacement}${selection.value.slice(selection.end)}`
  composerErrorText.value = ''
  const cursor = selection.start + replacement.length
  composerCursor.value = cursor
  void nextTick(() => {
    if (!stillCurrent()) return
    const textarea = composerTextareaEl.value
    if (!textarea) return
    textarea.focus({ preventScroll: true })
    textarea.setSelectionRange(cursor, cursor)
    resizeComposerTextarea()
  })
}

async function copyComposerSelection(selection: ComposerSelection): Promise<boolean> {
  const selectedText = selection.value.slice(selection.start, selection.end)
  if (!selectedText) return false
  try {
    await copyText(selectedText)
    restoreComposerSelection(selection)
    return true
  } catch {
    showToast('error', t("复制失败：当前环境无法访问剪贴板"))
    return false
  }
}

async function cutComposerSelection(selection: ComposerSelection): Promise<void> {
  if (composerInputDisabled.value || !await copyComposerSelection(selection)) return
  replaceComposerSelection(selection, '')
}

async function pasteIntoComposer(selection: ComposerSelection): Promise<void> {
  if (composerInputDisabled.value) return
  try {
    if (!navigator.clipboard?.readText) throw new Error('clipboard unavailable')
    const clipboardText = await navigator.clipboard.readText()
    replaceComposerSelection(selection, clipboardText)
  } catch {
    showToast('error', t("粘贴失败：当前环境无法读取剪贴板"))
  }
}

function selectAllComposerText(selection: ComposerSelection): void {
  const textarea = restoreComposerSelection(selection)
  textarea?.select()
  composerCursor.value = selection.value.length
}

function openComposerContextMenu(event: MouseEvent): void {
  // On Android, leave textarea editing to the native menu. The custom Paste
  // action reads navigator.clipboard, which WebView may deny even for a tap.
  if (appRuntime.platform === 'mobile') return
  const textarea = composerTextareaEl.value
  if (!textarea) return
  const selection: ComposerSelection = {
    start: textarea.selectionStart,
    end: textarea.selectionEnd,
    direction: textarea.selectionDirection,
    value: textarea.value,
  }
  const hasSelection = selection.start !== selection.end
  const items: ContextMenuEntry[] = [
    {
      id: 'composer-cut',
      get label() { return t("剪切") },
      icon: Scissors,
      shortcut: 'Ctrl+X',
      disabled: composerInputDisabled.value || !hasSelection,
      action: () => cutComposerSelection(selection),
    },
    {
      id: 'composer-copy',
      get label() { return t("复制") },
      icon: Copy,
      shortcut: 'Ctrl+C',
      disabled: !hasSelection,
      action: () => copyComposerSelection(selection),
    },
    {
      id: 'composer-paste',
      get label() { return t("粘贴") },
      icon: ClipboardPaste,
      shortcut: 'Ctrl+V',
      disabled: composerInputDisabled.value,
      action: () => pasteIntoComposer(selection),
    },
    { type: 'separator', id: 'composer-edit-separator' },
    {
      id: 'composer-select-all',
      get label() { return t("全选") },
      icon: TextSelect,
      shortcut: 'Ctrl+A',
      disabled: !selection.value,
      action: () => selectAllComposerText(selection),
    },
  ]
  openContextMenu({
    event,
    items,
    ownerId: 'composer-input',
    ariaLabel: '输入框编辑操作',
    panelAttributes: { 'data-composer-context-menu': true },
  })
}

function focusComposer(cursor: number) {
  void nextTick(() => {
    const textarea = composerTextareaEl.value
    if (!textarea) return
    textarea.focus()
    textarea.setSelectionRange(cursor, cursor)
  })
}

function resizeComposerTextarea() {
  composerTextareaEl.value?.resize()
}

function setShallowThinking(enabled: boolean) {
  // Route through the composable so the whole group is persisted once.
  executionControls.selectShallowThinking(enabled)
}

async function createProvider(payload: CoreSettingsProviderPayload) {
  try {
    loadError.value = null
    const result = await requestConfigOperation('config.provider.create', payload as unknown as Record<string, unknown>)
    await loadModelOptions()
    if (payload.model_group_name) await ensureCreatedModelsInGroup(payload.model_group_name, result)
    setRuntimeStatus(t("供应商已添加"))
  } catch (error) {
    setLoadError(error instanceof Error ? error.message : String(error))
  }
}

/** Same catalog persistence as the event handlers, with errors propagated to
 * the still-open settings editor instead of treating emission as success. */
async function persistSettingsCatalog(operation: import('@/components/CoreSettings.vue').SettingsCatalogMutation, payload: Record<string, unknown>): Promise<void> {
  const methods = {
    'create-provider': 'config.provider.create', 'update-provider': 'config.provider.update',
    'create-model': 'config.models.upsert', 'update-model': 'config.models.upsert',
    'create-model-group': 'config.model_group.create', 'update-model-group': 'config.model_group.update',
    'set-model-group-members': 'config.model_group.members.set', 'create-model-with-provider': 'config.model.create_with_provider',
  }
  const isGroupMutation = ['create-model-group', 'update-model-group', 'set-model-group-members', 'create-model-with-provider'].includes(operation)
  const params = {
    ...payload,
    ...(['create-model', 'update-model'].includes(operation) ? { scope: 'global' } : {}),
    ...(isGroupMutation && modelGroupsRevision.value !== undefined ? { expected_revision: modelGroupsRevision.value } : {}),
  }
  const result = await requestConfigOperation(methods[operation], params)
  setRuntimeStatus(t('已保存'))
  // The write has committed. A later catalog refresh/association failure
  // must not turn it into a retryable create and duplicate saved records.
  try {
    await loadModelOptions()
    if (operation === 'create-provider' && payload.model_group_name) await ensureCreatedModelsInGroup(String(payload.model_group_name), result)
    if (isGroupMutation) await loadModelGroups()
  } catch (cause) {
    showToast('error', t('配置已保存，但未能完成同步：{0}', { 0: messageFromError(cause) }), 8000)
  }
}

// ---- 首次启动引导 ----

async function onboardingCreateProvider(payload: CoreSettingsProviderPayload & { onboarding_request_id?: string }) {
  // user:“开局的引导体验极差且有bug”+(直接采用保存回执；刷新列表或建分组失败时不重复添加供应商。)
  const result = await appRuntime.requestRpc('config.provider.create', { ...payload })
  const provider = result.provider as RawProvider
  const models = result.models as RawModel[]
  availableProviders.value = [...availableProviders.value.filter(item => item.id !== provider.id), provider]
  const createdIds = new Set(models.map(model => model.id))
  availableModels.value = [...availableModels.value.filter(model => !createdIds.has(model.id)), ...models]
  const seedModelId = payload.models?.find(model => model.is_default)?.model_id
  // user:“优选一些模型启用，其他默认不启用”+(重试按实际保存状态，不把用户已停用的型号选回当前会话。)
  const seed = models.find(model => model.enabled !== false && model.model_id === seedModelId)
  if (!defaultModelId.value && seed) defaultModelId.value = seed.id
  setRuntimeStatus(t("供应商已添加"))
  if (payload.model_group_name) {
    void ensureCreatedModelsInGroup(payload.model_group_name, result)
      .catch(error => setLoadError(messageFromError(error)))
  }
}

function reopenOnboarding() {
  showOnboarding.value = true
}

function skipOnboarding() {
  if (firstRunSetupVisible.value) firstRunDismiss()
  showOnboarding.value = false
}

// user:“不是针对第一个对话的设置”+(代理偏好落到全局设置，新人引导本地只保存完成状态。)
function loadOnboardingPreferences() {
  return loadAgentPreferences(requestConfigOperation)
}

// user:“语言配置应该在真·首屏”+(未配置模型时也可立即保存并切换界面语言。)
function saveOnboardingLanguage(locale: UiLanguage) {
  return saveUiLanguage(requestConfigOperation, locale)
}

async function saveOnboardingPreferences(next: FirstRunAgentPreferences, saved: FirstRunAgentPreferences) {
  try {
    await saveAgentPreferences(requestConfigOperation, next, saved)
  } finally {
    defaultPermissionPreset.value = saved.permissionPreset
  }
}

function finishOnboarding() {
  if (firstRunSetupVisible.value) firstRunMemoryState.value = writeFirstRunMemory({ setupCompleted: true })
  showOnboarding.value = false
}

async function updateProvider(payload: CoreSettingsProviderPayload) {
  await mutateConfig('config.provider.update', payload, t("供应商已更新"))
}

function deleteProvider(providerId: string) {
  const provider = availableProviders.value.find((item) => item.id === providerId)
  askConfirm({
    get title() { return t("删除供应商及其模型配置？") },
    detail: provider?.name || providerId,
    action: () => mutateConfig('config.provider.delete', { provider_id: providerId }, t("供应商已删除")),
  })
}

async function createModel(payload: CoreSettingsModelPayload) {
  await mutateConfig('config.models.upsert', { scope: 'global', ...payload }, t("模型已添加"))
}

async function updateModel(payload: CoreSettingsModelPayload) {
  await mutateConfig('config.models.upsert', { scope: 'global', ...payload }, t("模型已更新"))
}

function deleteModel(modelRecordId: string) {
  const model = availableModels.value.find((item) => item.id === modelRecordId)
  askConfirm({
    get title() { return t("删除模型配置？") },
    detail: model?.display_name || model?.model_id || modelRecordId,
    action: () => mutateConfig('config.models.delete', { scope: 'global', model_id: modelRecordId }, t("模型已删除")),
  })
}

async function setDefaultModel(modelId: string) {
  await mutateConfig('config.models.set_default', { scope: 'global', model_id: modelId }, t("已设为默认模型"))
}

async function ensureCreatedModelsInGroup(groupName: string, result: Record<string, unknown>) {
  const createdModels = Array.isArray(result.models) ? result.models : []
  const createdIds = createdModels.flatMap((item) => {
    if (!item || typeof item !== 'object') return []
    const id = String((item as Record<string, unknown>).id || '').trim()
    return id ? [id] : []
  })
  if (!createdIds.length) return
  await loadModelGroups()
  let group = modelGroups.value.find(item => item.name.toLocaleLowerCase() === groupName.toLocaleLowerCase())
  if (!group) {
    await requestConfigOperation('config.model_group.create', {
      name: groupName,
      ...(modelGroupsRevision.value !== undefined ? { expected_revision: modelGroupsRevision.value } : {}),
    })
    await loadModelGroups()
    group = modelGroups.value.find(item => item.name.toLocaleLowerCase() === groupName.toLocaleLowerCase())
  }
  if (!group) throw new Error(t("无法创建模型组 {0}", { 0: groupName }))
  await requestConfigOperation('config.model_group.members.set', {
    group_id: group.id,
    model_ids: [...new Set([...group.model_ids, ...createdIds])],
    ...(modelGroupsRevision.value !== undefined ? { expected_revision: modelGroupsRevision.value } : {}),
  })
  await loadModelGroups()
}

async function createModelGroup(payload: { name: string }) {
  await mutateModelCatalog('config.model_group.create', {
    ...payload,
    ...(modelGroupsRevision.value !== undefined ? { expected_revision: modelGroupsRevision.value } : {}),
  }, t("模型组已创建"))
}

async function updateModelGroup(payload: { group_id: string; name: string }) {
  await mutateModelCatalog('config.model_group.update', {
    ...payload,
    ...(modelGroupsRevision.value !== undefined ? { expected_revision: modelGroupsRevision.value } : {}),
  }, t("模型组已更新"))
}

function deleteModelGroup(groupId: string) {
  const group = modelGroups.value.find((item) => item.id === groupId)
  askConfirm({
    get title() { return t("删除模型组（模型保留）？") },
    detail: group?.name || groupId,
    action: () => mutateModelCatalog('config.model_group.delete', {
      group_id: groupId,
      ...(modelGroupsRevision.value !== undefined ? { expected_revision: modelGroupsRevision.value } : {}),
    }, t("模型组已删除")),
  })
}

async function setModelGroupMembers(payload: { group_id: string; model_ids: string[] }) {
  await mutateModelCatalog('config.model_group.members.set', {
    ...payload,
    ...(modelGroupsRevision.value !== undefined ? { expected_revision: modelGroupsRevision.value } : {}),
  }, t("模型组成员已更新"))
}

async function createModelWithProvider(payload: Record<string, unknown>) {
  await mutateModelCatalog('config.model.create_with_provider', {
    ...payload,
    ...(modelGroupsRevision.value !== undefined ? { expected_revision: modelGroupsRevision.value } : {}),
  }, t("模型已创建并加入分组"))
}

async function mutateModelCatalog(method: string, params: object, successText: string) {
  try {
    loadError.value = null
    await requestConfigOperation(method, params as Record<string, unknown>)
    await Promise.all([loadModelOptions(), loadModelGroups()])
    setRuntimeStatus(successText)
  } catch (error) {
    setLoadError(error instanceof Error ? error.message : String(error))
  }
}

async function loadModelCatalogPreference() {
  try {
    const result = await requestConfigOperation('settings.get', { namespace: 'core.modelCatalog' })
    const value = result.value && typeof result.value === 'object'
      ? result.value as Record<string, unknown>
      : {}
    modelCatalogView.value = value.classification === 'group' ? 'group' : 'provider'
  } catch {
    // user:“类似的时序问题不要再犯，检查”+(读不到就保持当前分类方式：一次时序失败
    // 不该把用户选的「按分组」悄悄重置成「按供应商」)。
  }
}

async function updateModelCatalogView(value: CoreModelCatalogView) {
  if (modelCatalogView.value === value) return
  const previous = modelCatalogView.value
  modelCatalogView.value = value
  try {
    await requestConfigOperation('settings.update', {
      namespace: 'core.modelCatalog',
      value: { classification: value },
    })
  } catch (error) {
    modelCatalogView.value = previous
    const message = error instanceof Error ? error.message : String(error)
    showToast('error', t("模型分类方式保存失败，已回滚：{0}", { 0: message }))
  }
}

async function loadPermissionMode() {
  try {
    const result = await requestConfigOperation('settings.get', { namespace: 'core.runtimeControls' })
    const value = result.value && typeof result.value === 'object' ? result.value as Record<string, unknown> : {}
    const mode = value.permission_mode
    if (mode === 'read_only' || mode === 'limited_edit' || mode === 'full_edit') {
      permissionMode.value = mode
    }
    // user:“类似的时序问题不要再犯”+(读取失败时以前会拿默认值回写一次设置：一次瞬时失败
    // 就可能把电脑上的权限模式改掉。缺失值只留在界面上，等下一次读取或用户自己改)。
    if (value.permission_preset === 'ask' || value.permission_preset === 'auto' || value.permission_preset === 'full_access') {
      defaultPermissionPreset.value = value.permission_preset
    } else {
      // Accept the legacy policy spelling when present.
      defaultPermissionPreset.value = value.approval_policy === 'require' ? 'ask' : 'auto'
    }
    allowAccessOutsideWorkdir.value = Boolean(value.allow_access_outside_workdir)
    startupLoad.value.permission = true
  } catch (error) {
    // 读不到就保持界面默认，不回写、不吞掉，让上层决定重试。
    throw error
  }
}

async function updatePermissionMode(mode: 'read_only' | 'limited_edit' | 'full_edit') {
  const previous = permissionMode.value
  permissionMode.value = mode
  try {
    await requestConfigOperation('settings.update', {
      namespace: 'core.runtimeControls',
      value: { permission_mode: mode },
    })
  } catch (e) {
    // Roll back on failure — the UI must never show a security-relevant
    // mode that the backend did not persist (audit 17 S3).
    permissionMode.value = previous
    const message = e instanceof Error ? e.message : String(e)
    showToast('error', t("权限模式保存失败，已回滚：{0}", { 0: message }))
  }
}

async function updateAllowAccessOutsideWorkdir(value: boolean) {
  const previous = allowAccessOutsideWorkdir.value
  allowAccessOutsideWorkdir.value = value
  try {
    await requestConfigOperation('settings.update', {
      namespace: 'core.runtimeControls',
      value: { allow_access_outside_workdir: value },
    })
  } catch (e) {
    allowAccessOutsideWorkdir.value = previous
    const message = e instanceof Error ? e.message : String(e)
    showToast('error', t("工作目录外访问设置保存失败，已回滚：{0}", { 0: message }))
  }
}

async function mutateConfig(method: string, params: object, successText: string) {
  try {
    loadError.value = null
    await requestConfigOperation(method, params as Record<string, unknown>)
    await loadModelOptions()
    setRuntimeStatus(successText)
  } catch (error) {
    setLoadError(error instanceof Error ? error.message : String(error))
  }
}

async function requestConfigOperation(method: string, params: Record<string, unknown> = {}) {
  // user:“修”+(安装留足下载和校验时间，断线后由用户重试同一后台任务)。
  if (method === 'libraryfs.setup') return await appRuntime.requestRpc(method, params, 120_000)
  let lastError: Error | null = null
  const maxRetries = 5
  const baseDelay = 200
  for (let attempt = 0; attempt <= maxRetries; attempt++) {
    try {
      return await appRuntime.requestRpc(method, params)
    } catch (error) {
      lastError = error instanceof Error ? error : new Error(String(error))
      // user:“虽然消息发出去了，但是显示输入参数保存失败这个报错”+(服务器已经判定
      // 参数非法时立刻把原话交给界面；以前把它当网络抖动重试六次，用户等三秒多才
      // 看到一条被放大的错误，还在核心日志里留下六条同样的拒绝记录)。
      if (!isRetryableRpcError(lastError)) break
      if (attempt < maxRetries) {
        await new Promise((r) => setTimeout(r, baseDelay * 2 ** attempt))
        continue
      }
      break
    }
  }
  throw lastError ?? new Error(t("Core App Server 连接失败"))
}

// ── 软件更新（设置 → 关于与更新；启动时静默自动检查）──
const updateState = useCoreUpdateState((method, params) => {
  // This APK always belongs to the phone, even while the Workbench is paired
  // to a Windows computer. Never ask either Workbench to update the APK.
  const update = props.runtime.capabilities.localAppUpdate
  if (!update) return Promise.reject(new Error(t("手机更新服务不可用，请重启 Sunday M 后重试。")))
  return update(method, params)
})
provide(coreUpdateStateKey, updateState)
// 解构到 setup 顶层供模板使用（嵌套 ref 在模板中不会自动解包）
const {
  status: updateStatus,
  currentVersion: updateCurrentVersion,
  latestVersion: updateLatestVersion,
  releaseNotes: updateReleaseNotes,
  download: downloadUpdate,
  installSupported: updateInstallSupported,
  installState: updateInstallState,
  installReceived: updateInstallReceived,
  installTotal: updateInstallTotal,
  installProgressLabel: updateInstallProgressLabel,
  installError: updateInstallError,
} = updateState

/**
 * 更新入口住在左侧竖栏（远程连接上方那一枚圆角图标），所以这里只准备它的
 * 说明文字与动作：同一个状态在竖栏里没有多余的地方写句子，全部收进 title；
 * 具体流程仍旧是设置里那张卡片的同一套下载/安装调用。
 */
const updateRailAction = computed<'download' | 'install'>(
  () => (updateInstallState.value === 'downloaded' ? 'install' : 'download'),
)
const updateRailLabel = computed(() => {
  const version = updateLatestVersion.value
  if (updateInstallState.value === 'downloading') {
    return updateInstallProgressLabel.value || t("正在下载 v{0}…", { 0: version })
  }
  if (updateInstallState.value === 'downloaded') {
    return t("更新 v{0} 已下载并校验，点击安装", { 0: version })
  }
  if (!updateInstallSupported.value) {
    return t("发现新版本 v{0}，点击打开下载页", { 0: version })
  }
  return t("发现新版本 v{0}，点击下载", { 0: version })
})
function startUpdateDownload() {
  if (updateInstallSupported.value) {
    void updateState.downloadInstaller()
    return
  }
  void downloadUpdate()
}
function installUpdateNow() {
  void updateState.runInstaller()
}

// ── 更新卡片 ──
// 卡片与「关于与更新」共用一次下载。Android 仅在用户点击安装后交给系统确认。
const appRailRef = ref<{ updateButton?: HTMLElement | null } | null>(null)
const updateCardOpen = ref(false)
const showUpdateShortcut = computed(() => updateStatus.value === 'update_available' || updateCardOpen.value
  || ['downloading', 'downloaded', 'installing'].includes(updateInstallState.value))
const updateRailOrigin = computed(() => appRailRef.value?.updateButton ?? null)
const updateCardState = computed<'idle' | 'downloading' | 'downloaded' | 'installing' | 'failed'>(() => {
  if (updateInstallState.value === 'downloading') return 'downloading'
  if (updateInstallState.value === 'downloaded') return 'downloaded'
  if (updateInstallState.value === 'installing') return 'installing'
  if (updateInstallError.value) return 'failed'
  return 'idle'
})

/**
 * 点击窗口工具区的更新按钮打开卡片。
 *
 * user:“再次点更新键后的卡片继承进度”+(开门先问一次主机：后台还在下载就接着显示同一条
 * 进度，已经下好就变成「立即安装」；不需要再点一次「更新」，也不会从 0 重来。)
 */
function onRailUpdate(): void {
  updateCardOpen.value = true
  void updateState.syncFromHost()
}

/** 卡片上的「更新 / 重试」：开始下载；已下载则直接进入安装。 */
function onUpdateConfirm(): void {
  if (updateInstallState.value === 'downloaded') {
    installUpdateNow()
    return
  }
  if (updateInstallState.value === 'downloading' || updateInstallState.value === 'installing') return
  startUpdateDownload()
}

/** 卡片上的「取消下载」：真的停掉传输；取消完卡片自己收回竖栏。 */
function onUpdateCardCancel(): void {
  void updateState.cancelDownload()
}

/** 按正常流程继续下载；安装仍由用户决定。 */
function onUpdateCardClosed(): void {
  updateCardOpen.value = false
}

function currentWorkRoot(): string {
  const session = sessions.value.find((item) => item.id === activeSessionId.value)
  const workRoot = session?.metadata?.work_root
  return typeof workRoot === 'string' ? workRoot : ''
}

async function updatePermissionPreset(preset: CorePermissionPreset) {
  const previous = defaultPermissionPreset.value
  defaultPermissionPreset.value = preset
  try {
    await requestConfigOperation('settings.update', {
      namespace: 'core.runtimeControls',
      value: { permission_preset: preset },
    })
  } catch (e) {
    defaultPermissionPreset.value = previous
    const message = e instanceof Error ? e.message : String(e)
    showToast('error', t("默认审批策略保存失败，已回滚：{0}", { 0: message }))
  }
}

let composerPersistence = Promise.resolve()
let composerPersistenceGeneration = 0

/**
 * Persist the whole "input parameter group" for the active session.
 *
 * user:“模式、权限、思考强度在下一步生效（即时生效）”+(同一个 RPC 既落库又通知
 * 运行中的回合；后端在没有任何运行时会忽略即时应用的部分)。
 */
/**
 * 把旧会话存档里的隐藏模式（auto）改写成工作模式。
 *
 * user:“不是删除代码，是隐藏 + 兼容…前端读到历史 auto 时按 work 处理，并且把存储值
 * 迁移成 work”+(不改后端、不改协议：auto 在存档里照样读得出来，这里用现成的
 * PATCH /sessions/{id} 只把 composer_state.active_mode 这一格改成 work，其余 metadata 原样带回)。
 * 迁移失败不回滚界面：界面已经按工作跑，下次打开这条会话会再试一次。
 */
async function migrateHiddenSessionRunMode(sessionId: string): Promise<void> {
  const session = sessions.value.find((item) => item.id === sessionId)
  const metadata = migrateSessionRunModeMetadata(session?.metadata)
  if (!metadata) return
  try {
    const updated = toSession(await requestJson<RawSession>(`/sessions/${encodeURIComponent(sessionId)}`, {
      method: 'PATCH',
      body: { metadata },
    }))
    sessions.value = sessions.value.map((item) => (
      item.id === sessionId ? { ...item, metadata: updated.metadata } : item
    ))
  } catch (error) {
    // 迁移不是用户动作，不弹错：界面按工作显示，存档下次打开再试。
    console.warn('[run-mode] 旧会话的模式迁移失败', error)
  }
}

function persistSessionComposerControls(controls: CoreComposerControls): Promise<void> {
  const sessionId = activeSessionId.value
  const session = sessions.value.find((item) => item.id === sessionId)
  if (!sessionId || !session || isPluginOwnedSession(session)) return Promise.resolve()
  const generation = ++composerPersistenceGeneration

  composerPersistence = composerPersistence.then(async () => {
    // Keep writes ordered so a quick mode → permission → thinking sequence
    // cannot leave the session with an older response that arrived last.
    try {
      const result = await requestConfigOperation(
        'session.composer.set',
        sessionComposerParams(sessionId, controls),
      )
      const updated = result.session as RawSession
      if (generation !== composerPersistenceGeneration) return
      sessions.value = sessions.value.map((item) => (
        item.id === sessionId ? { ...item, metadata: updated.metadata } : item
      ))
    } catch (error) {
      if (generation === composerPersistenceGeneration) {
        composerErrorText.value = t("输入参数保存失败：{0}", { 0: messageFromError(error) })
      }
    }
  })
  return composerPersistence
}

async function refreshPluginModes(): Promise<void> {
  try {
    setContributionsRpc(requestConfigOperation)
    // user:“实现这个插件，也正好实验我们的新插件架构”+(连接就绪后重新发现页面入口，不能只依赖侧栏首次挂载时的未就绪请求)。
    await Promise.all([refreshPluginUIModes(requestConfigOperation), ensureContributions(requestConfigOperation)])
    pluginModes.value = listModes()
    startupLoad.value.pluginModes = true
    if (!appModes.value.some((mode) => modeKey(mode) === activeAppModeKey.value)) {
      activeAppModeKey.value = 'core:agent'
      if (isActivePluginSession()) {
        workbench.disconnect()
        liveComposerController.resetForThreadChange()
        activeSessionId.value = null
        if (protagonistSession.value ?? coreSessions.value[0]) await selectSession((protagonistSession.value ?? coreSessions.value[0])!.id)
      }
    }
  } catch (error) {
    console.error('[plugins] UI mode list failed', error)
    // user:“类似的时序问题不要再犯，检查”+(一次失败不代表插件没了：读到过列表就留着，
    // 后面补齐再刷新；从没读到过才清空并把界面退回核心模式)。
    if (startupLoad.value.pluginModes) return
    pluginModes.value = []
    if (activePluginMode.value) {
      activeAppModeKey.value = 'core:agent'
      if (isActivePluginSession()) {
        workbench.disconnect()
        liveComposerController.resetForThreadChange()
        activeSessionId.value = null
        if (protagonistSession.value ?? coreSessions.value[0]) await selectSession((protagonistSession.value ?? coreSessions.value[0])!.id)
      }
    }
  }
}

async function handleCapabilitiesChanged(_refreshDesktop = false): Promise<void> {
  await refreshPluginModes()
  if (activeSessionId.value) await liveComposerController.loadCommandCatalog(activeSessionId.value)
}

const switchModeSession = createModeSessionState({
  mode: activeAppModeKey,
  session: activeSessionId,
  draft: composerText,
  sessions: () => sessions.value,
  reset: () => liveComposerController.resetForThreadChange(),
  select: selectSession,
})

async function selectAppMode(mode: PluginMode): Promise<void> {
  if (!appModes.value.some((candidate) => modeKey(candidate) === modeKey(mode))) return
  await switchModeSession(modeKey(mode))
}

function cycleAppMode(): void {
  const modes = appModes.value
  if (modes.length < 2) return
  const index = modes.findIndex((mode) => modeKey(mode) === activeAppModeKey.value)
  void selectAppMode(modes[(index + 1) % modes.length])
}

function selectAppModeByKey(id: string): void {
  const mode = appModes.value.find((candidate) => modeKey(candidate) === id)
  if (mode) void selectAppMode(mode)
}

watch([activeAppMode, appModes], ([mode, modes]) => {
  emit('mobile-mode-state', {
    label: mode.title,
    title: nextAppModeTitle.value,
    canToggle: modes.length > 1,
    activeId: modeKey(mode),
    options: modes.map((candidate) => ({ id: modeKey(candidate), label: candidate.title })),
  })
}, { immediate: true })

function invokeSidebarPrimaryAction(): void {
  const action = activePluginSurface.value?.sidebar?.onPrimaryAction
  if (action) {
    void Promise.resolve(action()).catch((error) => {
      composerErrorText.value = messageFromError(error)
    })
    return
  }
  openProjectCreate()
}

function handleShellNewSession(): void {
  invokeSidebarPrimaryAction()
}

function handleSidebarSession(id: string): void {
  requestSettingsNavigation(() => {
    const action = activePluginSurface.value?.sidebar?.onSelectSession
    if (action) {
      void Promise.resolve(action(id)).catch((error) => {
        composerErrorText.value = messageFromError(error)
      })
      return
    }
    // user:“中间消失了”+(从 Agent 侧栏点选会话时切回聊天主区，同时保留原有标签和分屏)。
    fullAreaView.value = null
    if (appRuntime.platform !== 'mobile' && (workspace.state.layout !== 'agent' || workspace.state.mainTab)) {
      workspace.setLayout('agent')
    }
    void selectSession(id)
  })
}

function handleSidebarProject(id: string): void {
  const action = activePluginSurface.value?.sidebar?.onSelectProject
  if (action) {
    void Promise.resolve(action(id)).catch((error) => {
      composerErrorText.value = messageFromError(error)
    })
    return
  }
  openProjectActions(id)
}

function handleSidebarNewSession(projectGroupId: string): void {
  const action = activePluginSurface.value?.sidebar?.onNewSession
  if (action) {
    void Promise.resolve(action(projectGroupId)).catch((error) => {
      composerErrorText.value = messageFromError(error)
    })
    return
  }
  void createProjectSession(projectGroupId)
}

function openComposerModelCreate(providerId?: string): void {
  requestSettingsNavigation(() => {
    settingsSection.value = 'models'
    composerModelCreate.value = { providerId }
    fullAreaView.value = 'settings'
  })
}

function openSettings(section?: string, pairOnOpen = false): void {
  if (showSettings.value && section) {
    settingsRef.value?.requestSection(section)
    return
  }
  requestSettingsNavigation(() => {
    settingsSection.value = section
    settingsPairOnOpen.value = section === 'account' && pairOnOpen === true
    fullAreaView.value = fullAreaView.value === 'settings' ? null : 'settings'
  })
}

// 竖栏最后那一枚：远程连接是独立整版界面，不再有账号登录。
const pairOnAccountOpen = ref(false)
function openAccount(): void {
  pairOnAccountOpen.value = false
  openFullArea('account')
}
function openDesktopPairing(): void {
  pairOnAccountOpen.value = true
  openFullArea('account')
}

function openSearch(): void {
  openFullArea('search')
}

function openLibrary(): void {
  openFullArea('library')
}

function openArrange(): void {
  openFullArea('arrange')
}

/** Which plugins section the next open should land on (search hits target one). */
const pluginsSection = ref<string | undefined>(undefined)
/** 从设置进入插件页时，返回键的目标是设置本身。 */
const pluginsBackToSettings = ref(false)

// 项目设置的当前分区：会话栏导航与页面双向同步。
const projectSettingsSection = ref<string | undefined>(undefined)

function openPlugins(section?: string): void {
  pluginsBackToSettings.value = false
  if (section || appRuntime.platform === 'mobile') pluginsSection.value = section
  openFullArea('plugins')
}
// user:“插件与远程收进设置”+(手机设置里的插件分区：进入同一个插件页，返回落在设置)。
function openPluginsFromSettings(section?: string): void {
  openPlugins(section)
  pluginsBackToSettings.value = true
}

function openPluginsFromSearch(target: { section: 'plugins' | 'skills' | 'hooks'; id?: string }): void {
  closeFullArea()
  openPlugins(target.section)
}

/** A task hit with no message to land on: open it like the sidebar does. */
function openSessionFromSearch(sessionId: string): void {
  closeFullArea()
  showAgentForSession()
  void selectSession(sessionId)
}

// user:“做全”+(搜索会话与新建任务回到 Agent，已经打开的 Browser 标签继续保留)。
function showAgentForSession(): void {
  if (appRuntime.platform !== 'mobile' && workspace.state.layout === 'browser') selectDesktopLayout('agent')
}

/**
 * 文件命中行：先核实真实路径，再按类型在分屏里打开（文本进编辑器、图片/文档进预览器）；
 * 分屏不可用的端才回落到系统默认应用。不走带重试的配置通道——打不开要立刻说话，
 * 不能让用户在被重试的等待里沉默几秒。失败向上抛，由搜索面在结果旁边显示。
 */
async function openFileFromSearch(hit: { path: string; line?: number }): Promise<void> {
  const path = String(hit.path || '').trim()
  if (!path) throw new Error(t("这一行没有可打开的文件路径"))
  const projectId = activeProjectId.value ?? selectedProjectId.value
  if (!projectId) throw new Error(t("当前没有可用的项目，无法打开文件"))
  const workRoot = currentWorkRoot()
  // user:“默认打开也跟文本文件一样 用分屏预览打开”+(搜索命中不再丢给系统应用，默认进分屏)。
  if (appRuntime.platform !== 'mobile') {
    let actual = path
    if (transport) {
      const query = new URLSearchParams({ path, ...(workRoot ? { work_root: workRoot } : {}) })
      const response = await transport.request<TransportHttpResponse>({ kind: 'http', method: 'GET', path: `/files/resolve-reference?${query.toString()}` })
      const result = response.status === 200 ? JSON.parse(new TextDecoder().decode(response.body)) : null
      if (typeof result?.path === 'string' && result.path) actual = result.path
    }
    if (openFileInSplit(workspace, actual, { workRoot, projectId })) return
  }
  await appRuntime.requestRpc('artifact.open', { project_id: projectId, path })
}

/**
 * The shortcut rows the search dialog shows while the query is empty.
 * Only commands this host really has: the phone has no terminal or preview, so
 * it passes fewer of them instead of advertising what it cannot do.
 */
const searchCommands = computed<SearchCommand[]>(() => {
  const commands: SearchCommand[] = [
    { id: 'new-task', get label() { return t("新任务") }, group: '建议', shortcut: 'Ctrl+N', icon: Plus, run: () => void createStartPageSession() },
    { id: 'open-workspace', get label() { return t("打开工作区") }, group: '建议', shortcut: 'Ctrl+O', icon: FolderOpen, run: () => { showProjectPicker.value = true } },
    { id: 'settings', get label() { return t("设置") }, group: '建议', icon: Settings, run: () => openSettings() },
  ]
  if (workspace.state.layout === 'agent' || appRuntime.platform === 'mobile') {
    commands.push({ id: 'toggle-sidebar', label: t('切换侧栏'), group: '面板', shortcut: 'Ctrl+B', icon: PanelLeft, run: toggleProjectSidebar })
  }
  if (appRuntime.platform !== 'mobile') {
    // user:“把你审查出的问题给处理掉”+(从桌面命令面板打开实际远控页面)。
    if (appRuntime.platform === 'desktop' && appRuntime.capabilities.desktopWindow) {
      commands.push({ id: 'open-remote-desktop', label: t('远程桌面'), group: '面板', icon: Globe, run: () => openFullArea('remote-desktop') })
    }
    commands.push(

      { id: 'auxiliary-chat', label: t('辅助对话'), group: '面板', icon: Columns2, run: () => { auxiliaryWorkspace.open() } },
      { id: 'split-right', label: t('向右分屏'), group: '面板', icon: Columns2, run: () => { workspace.split(workspace.state.activePane, 'right') } },
      { id: 'split-bottom', label: t('向下分屏'), group: '面板', icon: Columns2, run: () => { workspace.split(workspace.state.activePane, 'bottom') } },
      { id: 'split-toggle', label: t('收起 / 恢复分屏'), group: '面板', icon: Columns2, run: () => workspace.toggle() },
      { id: 'open-browser', label: t('打开浏览器'), group: '面板', icon: Globe, run: () => openBrowserFromRail() },
      { id: 'open-browser-float', label: t('悬浮浏览器'), group: '面板', icon: PictureInPicture2, run: () => openBrowserFloatFromRail() },
      { id: 'open-link-in-browser', label: t('在当前页打开链接'), group: '面板', icon: Globe, run: () => void openLinkFromClipboard() },
    )
  }
  return commands
})

function closePlugins(): void {
  closeFullArea()
  void refreshPluginModes()
}

watch(pluginModes, () => {
  if (!appModes.value.some((mode) => modeKey(mode) === activeAppModeKey.value)) {
    activeAppModeKey.value = 'core:agent'
  }
})

function syncActiveSessionStatus(status: string) {
  const sessionId = activeSessionId.value
  if (!sessionId) return
  const index = sessions.value.findIndex((item) => item.id === sessionId)
  if (index < 0) return
  const next = [...sessions.value]
  next[index] = { ...next[index], status, updatedAt: new Date().toISOString() }
  sessions.value = next
}

async function loadModelOptions() {
  try {
    const providersResponse = await requestConfigOperation('config.providers.list')
    const modelsResponse = await requestConfigOperation('config.models.list')
    availableProviders.value = Array.isArray(providersResponse.providers)
      ? providersResponse.providers as RawProvider[]
      : []
    availableModels.value = Array.isArray(modelsResponse.models)
      ? modelsResponse.models as RawModel[]
      : []
    // 读到了才算数：空列表也是一种结论，但「没读到」不是。
    startupLoad.value.models = true
    // There is no global default model: the composer inherits the main-chat
    // scene's most recently used model. An empty value means "nothing to
    // inherit" — the composer then shows no model rather than some default.
    const sceneModels = (modelsResponse as { scene_models?: Record<string, unknown> }).scene_models
    const sceneModelId = sceneModels && typeof sceneModels.chat === 'string' ? sceneModels.chat : ''
    defaultModelId.value = sceneModelId
  } catch (error) {
    // 清空只在重试耗尽之后发生；重试由 loadInitialData 的 withRetry 负责。
    if (availableModels.value.length === 0) {
      availableProviders.value = []
      defaultModelId.value = ''
    }
    throw error
  }
}

// Backend notices: an external edit to provider/model/settings files, or a
// model substituted because the inherited one disappeared. Both were silent
// before; the user must be told which config changed or which model ran.
async function drainConfigNotices() {
  try {
    const response = await requestConfigOperation('config.notices.drain')
    const notices = Array.isArray(response.notices) ? response.notices : []
    for (const notice of notices) {
      const message = String((notice as { message?: unknown })?.message || '').trim()
      if (message) showToast('notice', message, 8000)
    }
  } catch {
    // Notice delivery must never break the app.
  }
}

let sessionListTimer: ReturnType<typeof setInterval> | null = null

/**
 * 会话列表的兜底刷新。
 *
 * user:“如果在电脑的库里面，那我没看见，很有可能的原因就是电脑这边没有前端更新”
 * +(新会话、标题、状态都可能由另一台设备或定时任务改掉；旧版 Core 不会把
 *  「新会话」广播给没订阅它的连接，界面就一直停在打开时那份列表。这里每 20 秒对一次
 *  服务端，只在页面可见时发，失败就等下一轮)。
 */
function startSessionListPolling(): void {
  if (sessionListTimer !== null) return
  sessionListTimer = setInterval(() => {
    if (typeof document !== 'undefined' && document.visibilityState !== 'visible') return
    void refreshSessions().catch(() => undefined)
  }, 20_000)
}

let configNoticeTimer: ReturnType<typeof setInterval> | null = null

function startConfigNoticePolling(): void {
  if (configNoticeTimer !== null) return
  configNoticeTimer = setInterval(() => {
    void drainConfigNotices()
  }, 15000)
}

function toSession(raw: RawSession): CoreSessionListItem {
  return {
    completionId: typeof raw.completion_id === 'string' ? raw.completion_id || undefined : undefined,
    id: raw.id,
    title: raw.title || raw.id,
    createdAt: raw.created_at || raw.createdAt || '',
    updatedAt: raw.updated_at || raw.updatedAt,
    // Without this the sidebar has no project to file the session under, and every
    // project looks empty however many sessions the core returns.
    project_id: raw.project_id || raw.groupId || undefined,
    status: raw.status,
    metadata: raw.metadata,
  }
}

function messageFromError(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

async function loadModelGroups() {
  try {
    const response = await requestConfigOperation('config.model_groups.list')
    const rawGroups = Array.isArray(response.groups) ? response.groups : []
    modelGroups.value = rawGroups.flatMap((item) => {
      if (!item || typeof item !== 'object') return []
      const record = item as Record<string, unknown>
      const id = String(record.id || '').trim()
      if (!id) return []
      return [{
        id,
        name: String(record.name || id),
        model_ids: Array.isArray(record.model_ids)
          ? record.model_ids.map(value => String(value)).filter(Boolean)
          : [],
        revision: Number.isFinite(Number(record.revision)) ? Number(record.revision) : undefined,
        is_system: record.is_system === true,
      }]
    })
    const revision = Number(response.revision)
    modelGroupsRevision.value = Number.isFinite(revision) ? revision : undefined
    startupLoad.value.modelGroups = true
  } catch (error) {
    throw error
  }
}


watch(composerText, () => {
  void nextTick(resizeComposerTextarea)
})

// user:“架构调整，输入框的信息作为‘输入参数组’按会话持久化保存”
// +(模型的会话记忆并入整组写入，不再单独 PATCH；由 onControlsChanged 触发。)

// ── 首屏分批挂载：先出最近 10 个回合，其余回合空闲时分页补齐 ──
// 初始窗口小、首绘快；补齐走空闲回调，不与流式帧抢主线程。每页复用滚动
// 加载的锚定纪律：采集首条可见消息的视口坐标 → 加宽窗口 → 还原（两遍，
// 第二遍吸收异步撑高的元素），用户正读历史时视口不跳。投影数组顺序即真实
// 时序，补挂的行全部位于既有行之上，DOM 顺序永不重排。与用户滚动触发的
// 历史加载共用同一把 historyPageLoading 页锁，两个来源不互相插页。
// 补齐有页数上限（见 useIdleHistoryMount 的 IDLE_HISTORY_MAX_BATCHES）：
// 巨型线程到顶即停，剩余历史由用户上翻时的按需加载接手。progress 让"在等
// 服务端分页的空气页"不占预算也不空转。
const idleHistoryMount = createIdleHistoryMount({
  hasMoreHistory,
  busy: historyPageLoading,
  loadMoreHistory,
  progress: () => messages.value.length,
  captureAnchor: () => {
    const el = threadScrollEl.value
    if (!el) return null
    return {
      sessionId: activeSessionId.value,
      anchor: captureThreadHistoryAnchor(el),
      prevScrollTop: el.scrollTop,
      prevHeight: el.scrollHeight,
    }
  },
  restoreViewport: (anchor) => {
    const el = threadScrollEl.value
    const state = anchor as {
      sessionId: string | null
      anchor: ThreadHistoryAnchor | null
      prevScrollTop: number
      prevHeight: number
    } | null
    if (!el || !state) return
    // 页面在途时会话被切走：旧会话的锚点与高度差都对新会话没有意义，直接放弃
    // 这一遍还原（新会话的补齐由它自己的排页重新起步）。
    if (state.sessionId !== activeSessionId.value) return
    restoringHistoryAnchor = true
    try {
      if (!restoreThreadHistoryAnchor(el, state.anchor) && el.scrollHeight > state.prevHeight) {
        el.scrollTop = state.prevScrollTop + (el.scrollHeight - state.prevHeight)
      }
      historyScrollCeiling = el.scrollTop
      threadScroll.handleScroll()
      outlineNavigator.value?.updateScroll()
    } finally {
      restoringHistoryAnchor = false
    }
  },
  afterDomUpdate: nextTick,
  afterFrame: afterHistoryLayoutFrame,
})

// 补齐只在页锁空闲时排页；锁被用户滚动加载占用时那一次排页会让路，所以锁一
// 释放也要重排一次，否则补齐链断在半途——用户随后向上翻历史仍要现挂。
watch([messages, hasMoreHistory, historyPageLoading], () => {
  if (!historyPageLoading.value && hasMoreHistory.value) idleHistoryMount.schedule()
})
watch(activeSessionId, () => idleHistoryMount.cancel())

watch([activeSessionId, messages, latestStatus], ([threadId]) => {
  void refreshGoal(threadId)
})

function openLeftSidebar(): void {
  shellRef.value?.openLeftDrawer()
}

// user:"核心/ui/src/app/LamToolsApp.vue（只加一行安装 overlayAction 的调用，必须 mobile 守卫）"+
// (宿主事件只在手机上有；桌面端没有悬浮环，所以整条安装是 mobile 专属)。
function navigateOverlayChat(surface: 'detail' | 'list', onReady?: () => void): void {
  requestSettingsNavigation(() => {
    fullAreaView.value = null
    mobileContextOpen.value = false
    mobileSessionSettingsOpen.value = false
    mobileRenameSessionId.value = null
    if (mobilePageId.value) leaveMobilePage()
    else mobileTabsOpen.value = false
    mobileChatSurface.value = surface === 'detail' && activeSessionId.value ? 'detail' : 'list'
    onReady?.()
  })
}

if (appRuntime.platform === 'mobile') {
  const fillOverlayDraft = createOverlayDraftHandoff({
    sessionId: activeSessionId,
    composerText,
    workspace: () => appRuntime.workspaceControl?.activeId.value ?? '',
    onDeferredReady: () => navigateOverlayChat('detail', () => {
      void nextTick(() => resizeComposerTextarea())
    }),
  })
  void installOverlayAction({
    fillComposer: (text) => navigateOverlayChat('detail', () => {
      fillOverlayDraft(text)
      void nextTick(() => resizeComposerTextarea())
    }),
    openChat: () => navigateOverlayChat('detail'),
    openSessions: () => navigateOverlayChat('list'),
  })
}

function handleStudyOpenSearch(): void {
  openSearch()
}


// user:“将大的前端文件拆分成小块”+(主应用只把共享状态交给页面适配器)。
const trayRealtimeEntry = ref<InstanceType<typeof RealtimeModeEntry> | null>(null)
useTrayMainSource({
  enabled: appRuntime.platform === 'desktop',
  sessions: () => sessions.value,
  theme: () => effectiveThemeMode.value,
  realtime: () => trayRealtimeEntry.value?.trayState() ?? 'unavailable',
  async toggleRealtime() {
    const reveal = await trayRealtimeEntry.value?.toggleFromTray() ?? true
    if (reveal) {
      closeFullArea()
      showAgentForSession()
      shellRef.value?.openLeftDrawer()
    }
    return reveal
  },
  rpc: appRuntime.requestRpc,
  async navigate(action) {
    switch (action.type) {
      case 'settings': if (fullAreaView.value !== 'settings') openSettings(); break
      case 'all-sessions': closeFullArea(); showAgentForSession(); shellRef.value?.openLeftDrawer(); break
      case 'session': openSessionFromSearch(action.id); break
      case 'manage-proxy': await openEasyNet('proxy'); break
      case 'manage-downloads': await openEasyNet('transfer'); break
    }
  },
})

const pageBindings = useCorePageBindings({
  activeAppModeKey, activeProjectId, agentsContent, agentsError, agentsLoading, agentsSaving,
  allowAccessOutsideWorkdir, appRuntime, arrangeHeading, arrangeRef, availableModels, availableProviders,
  closeFullArea, closeProjectSettings, commandShellPlatform, contentWidth, createModel, createModelGroup,
  createModelWithProvider, createProvider, currentWorkRoot, defaultPermissionPreset, deleteModel, deleteModelGroup,
  deleteProvider, density, effectiveThemeMode, handleCapabilitiesChanged, jumpToSearchedMessage, jumpToStudySearchHit,
  lastWorkbenchEvent, libraryHeading, libraryRef, libraryRefreshTick, modelCatalogView, modelGroups, openDesktopPairing, pairOnAccountOpen,
  openFileFromSearch, openLibraryProjectFile, openLibraryNoteAgent, openPluginsFromSearch, openPluginsFromSettings, openSessionFromSearch, persistSettingsCatalog, pluginsSection, projectActionError,
  projectActionLoading, projectClient, projectNameDraft, projectSettingsRef, projectSettingsSection, projectSettingsSessionId,
  refreshAgentsContent, renameProject, reopenOnboarding, requestConfigOperation, saveAgents, searchCommands,
  selectedProject, selectedProjectId, sessions, setDefaultModel, setModelGroupMembers, settingsRef,
  pickPlanImportFile, settingsSection, startPlanFromLibrary, startPlanActionFromLibrary, theme, themeMode, themeSchedule,
  transport, uiPreferences, updateAllowAccessOutsideWorkdir, updateModel, updateModelCatalogView, updateModelGroup,
  updatePermissionPreset, updateProjectVisual, updateProvider, updateState, uploadArtifactFiles
})
// Only the main Settings page receives this one-shot composer action.
const primaryPageBindings = computed(() => {
  const request = composerModelCreate.value
  const bindings = pageBindings.value
  const reopenLocalModel = requestedLocalModelView.value
  const more = appRuntime.platform === 'mobile' ? { onOpenMobileMore: openFromMobileMore } : {}
  if (!request && !reopenLocalModel) return { ...bindings, settings: { ...bindings.settings, ...more } }
  return { ...bindings, settings: {
    ...bindings.settings,
    ...more,
    modelCreateRequest: request,
    reopenLocalModel,
    onLocalModelViewHandled: () => { requestedLocalModelView.value = false },
    onModelCreateRequestHandled: () => {
      if (composerModelCreate.value === request) composerModelCreate.value = null
    },
  } }
})

defineExpose({
  openAccount,
  openLeftSidebar,
  cycleAppMode,
  selectAppModeByKey,
  refreshPluginModes,
  openSearch,
  openLibrary,
  openSettings,
  openPlugins,
  openArrange,
  openProject,
})

// user:“主题损坏时仍可恢复”+(不依赖能进设置页：Ctrl+Alt+Shift+R 清掉编辑器发布的主题并重载)
window.addEventListener('keydown', (event) => {
  if (event.ctrlKey && event.altKey && event.shiftKey && event.key.toLowerCase() === 'r') {
    try {
      globalThis.localStorage?.removeItem(THEME_STUDIO_STORAGE_KEY)
    } catch {
      /* 存储不可用时直接重载，至少回到默认外观 */
    }
    location.reload()
  }
})

onMounted(() => {
  void uiPreferences.load()
  if (appRuntime.platform === 'desktop') void loadReadingPreferences()
  // user:“让 Agent Loop 能直接调用”+(主窗口负责把 Core 排队的浏览器指令翻译成 Tauri 命令)。
  startBrowserAgentBridge()
  // user:“会话里的链接可直接打开内置浏览器”+(宿主在这里注册真正的 opener，卸载时注销)。
  disposeBrowserEntry = registerBrowserEntry(openBrowserTarget)
  // user:“而且为什么这个点了发布之后 它的修改不生效啊”+
  // (发布过的主题必须在启动时恢复应用为正式样式，不能只活在编辑器打开期间。)
  applyStoredPublishedTheme()
  // 全窗口拖拽上传：window 级监听亮起遮罩（Tauri 需 dragDropEnabled: false 才走 HTML5 事件）
  window.addEventListener('dragover', handleWindowDragOver)
  window.addEventListener('dragleave', handleWindowDragLeave)
  window.addEventListener('drop', handleWindowDrop)
  // Ctrl+K 全局搜索（与侧边栏「搜索」同一个 SearchShell——统一入口）
  window.addEventListener('keydown', handleGlobalSearchKeydown)
  document.addEventListener('focusin', syncComposerFocus)
  document.addEventListener('focusout', syncComposerFocus)
  window.addEventListener('lamtools:open-search', handleStudyOpenSearch)
  window.addEventListener('lamtools:projects-synced', handleProjectsSynced)
  // The scroll composable owns the sentinel observer; the host only resets
  // per-session intent and lands the canonical surface at the latest message.
  watch([threadScrollEl, threadBottomSentinel], () => {
    threadScroll.reset()
    void threadScroll.scrollToBottom(true)
  }, { immediate: true })
  window.addEventListener('focus', refreshSidebarOrderOnFocus)
  void loadInitialData().then(() => sidebarOrderSync.refresh())
  // user:“类似的时序问题不要再犯，检查”+(手机从后台回来时隧道可能已经断了、数据可能
  // 还是启动前那份：给没读到的启动数据一次立刻补齐的机会，而不是等用户重开应用)。
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState !== 'visible') return
    startupReconcileAttempt = 0
    scheduleStartupReconcile(true)
    // 回到前台先对一次会话列表：期间可能有别的设备动过它。
    void refreshSessions().catch(() => undefined)
    void sidebarOrderSync.refresh()
  })
  startSessionListPolling()
  // External config edits and model substitutions must reach the user even
  // when no settings surface is open.
  startConfigNoticePolling()
  void drainConfigNotices()
  // 启动时仅由手机自己的 APK 更新服务检查，遵循既有用户开关。
  if (props.runtime.capabilities.localAppUpdate && readUpdateAutoCheck()) {
    void updateState.check()
  }
  // user:“再次点更新键后的卡片继承进度”+(进度属于主机、不属于某一张卡片：界面刚起来
  // 就先把主机手里的下载接回来，竖栏和卡片一打开显示的就是真实进度，而不是“还没开始”。)
  void updateState.syncFromHost()
  // 后端进程崩溃检测（Rust 侧监视线程发 backend-crashed）→ 显示恢复横幅
  // （audit 20 S3）。浏览器环境无 Tauri API，动态 import 静默跳过。
  if ((window as any).__TAURI_INTERNALS__) {
    void import('@tauri-apps/api/event').then(({ listen }) => {
      void listen('backend-crashed', () => {
        backendCrashed.value = true
      })
      // user:“ping完之后用一个合适的大小打开Sunday本体…这样最大程度复用”+
      // (Ping 发出后由 Rust 唤起主窗口并调到合适大小，这里切到对应会话。)
      void listen<{ projectId?: string | null; sessionId?: string }>('app://open-session', ({ payload }) => {
        const sessionId = String(payload?.sessionId || '')
        if (!sessionId) return
        // Rust 侧已经知道目标项目；先切项目再选会话，避免会话没有 work_root 时
        // 反查不到正确项目。
        const projectId = String(payload?.projectId || '')
        if (projectId) selectedProjectId.value = projectId
        void (async () => {
          try {
            await refreshSessions()
            await selectSession(sessionId)
          } catch (error) {
            composerErrorText.value = messageFromError(error)
          }
        })()
      })
    }).catch(() => {})
  }
})

onUnmounted(() => {
  window.removeEventListener('focus', refreshSidebarOrderOnFocus)
  sidebarOrderSync.reset()
  window.removeEventListener('dragover', handleWindowDragOver)
  window.removeEventListener('dragleave', handleWindowDragLeave)
  window.removeEventListener('drop', handleWindowDrop)
  window.removeEventListener('keydown', handleGlobalSearchKeydown)
  disposeBrowserEntry?.()
  disposeBrowserEntry = null
  document.removeEventListener('focusin', syncComposerFocus)
  document.removeEventListener('focusout', syncComposerFocus)
  window.removeEventListener('lamtools:open-search', handleStudyOpenSearch)
  window.removeEventListener('lamtools:projects-synced', handleProjectsSynced)
  if (configNoticeTimer !== null) {
    clearInterval(configNoticeTimer)
    configNoticeTimer = null
  }
  stopLatestActivityMotion()
  cancelHistoryCapMotion()
  historyScrollCeiling = null
  restoringHistoryAnchor = false
  workbench.disconnect()
})
</script>

<style>
@import '../styles/variables.css';
@import '../styles/base.css';
@import '../styles/message-stream.css';
@import '../styles/layout.css';
@import '../styles/theme-editor.css';
@import '../styles/library-surface.css';
@import '../styles/sunday-controls.css';
@import '../styles/raised-actions.css';

.plugin-mode-surface {
  flex: 1 1 auto;
  min-width: 0;
  min-height: 0;
}

.plugin-mode-surface > .plugin-mode-host {
  height: 100%;
}

.runtime-checklist-mobile {
  display: none;
}

@media (max-width: 640px) {
  .runtime-checklist-mobile {
    display: block;
    margin-bottom: var(--space-3);
  }
}

/* user:“把标题栏取消”+(后端崩溃提示沿用顶部提示位，并留出右上角系统按钮)。 */
.core-status-banner {
  position: fixed;
  top: var(--titlebar-offset, 0px);
  left: 0;
  right: var(--window-corner-width, 0px);
  z-index: var(--z-modal, 80);
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 8px 16px;
  background: var(--panel);
  border-bottom: 1px solid var(--line, rgba(128, 128, 128, 0.25));
  font-size: 13px;
}
.core-status-banner-text {
  flex: 1;
  color: var(--text);
}

/* ── 全窗口拖拽上传遮罩 ── */
.attachment-drop-overlay {
  position: fixed;
  inset: 0;
  z-index: var(--z-modal, 80);
  display: grid;
  place-items: center;
  background: color-mix(in srgb, var(--theme-main-background) 88%, transparent);
}
.attachment-drop-card {
  display: grid;
  place-items: center;
  gap: 8px;
  padding: 40px 64px;
  border: 2px dashed color-mix(in srgb, var(--green) 55%, transparent);
  border-radius: 16px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: color-mix(in srgb, var(--theme-main-subtle-background) 78%, transparent);
}
.attachment-drop-icon {
  color: var(--green);
}
.attachment-drop-title {
  margin: 0;
  font-size: 15px;
  font-weight: 700;
  color: var(--theme-main-text);
}
.attachment-drop-hint {
  margin: 0;
  font-size: 12px;
  color: color-mix(in srgb, var(--theme-main-text) 60%, transparent);
}

.wf-create-backdrop {
  position: fixed;
  inset: 0;
  z-index: var(--z-modal, 80);
  display: grid;
  place-items: center;
  background: rgba(0, 0, 0, 0.34);
}
.wf-create-card {
  width: 320px;
  max-width: calc(100vw - 32px);
  padding: 16px;
  border-radius: 14px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: var(--theme-main-background);
  border: 1px solid var(--theme-main-border);
  box-shadow: var(--shadow);
  display: grid;
  gap: 10px;
}
.wf-create-head {
  margin: 0;
}
.wf-create-head h2 {
  margin: 0;
  font-size: 15px;
  font-weight: 700;
  color: var(--theme-main-text);
}
.wf-create-input {
  width: 100%;
  height: 30px;
  box-sizing: border-box;
  border: 1px solid color-mix(in srgb, var(--theme-composer-text) 12%, transparent);
  border-radius: 7px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: color-mix(in srgb, var(--theme-composer-background) 70%, transparent);
  color: var(--theme-composer-text);
  caret-color: var(--theme-composer-text);
  padding: 0 8px;
  font: inherit;
  font-size: 13px;
  outline: 0;
}
.wf-create-input:focus {
  border-color: color-mix(in srgb, var(--theme-composer-text) 12%, transparent);
}
.wf-create-error {
  margin: 0;
  font-size: 11px;
  color: var(--red);
}
.wf-create-actions {
  display: flex;
  justify-content: flex-end;
  gap: 6px;
}
.wf-create-actions .btn--ghost,
.wf-create-actions .primary-btn {
  height: 28px;
  padding: 0 12px;
  border-radius: 7px;
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  border: 0;
  font-size: 12px;
  cursor: pointer;
}
.wf-create-actions .btn--ghost {
  background: transparent;
  color: color-mix(in srgb, var(--theme-main-text) 65%, transparent);
}
.wf-create-actions .primary-btn {
  background: color-mix(in srgb, var(--blue) 80%, transparent);
  color: color-mix(in srgb, var(--theme-backdrop-text) 90%, transparent);
  font-weight: 600;
}
.wf-create-actions .primary-btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* The zero-height sticky slot keeps the paging status above the viewport
   without inserting a new row into the message layout. */
.thread-history-cap-slot {
  position: sticky;
  top: var(--space-6, 32px);
  z-index: var(--z-edge-trigger, 35);
  height: 0;
  margin-block-end: calc(-1 * var(--space-4, 16px));
  display: flex;
  justify-content: center;
  overflow: visible;
  pointer-events: none;
}
.thread-history-cap {
  --text: var(--theme-main-text);
  display: inline-flex;
  align-items: center;
  gap: var(--space-2, 8px);
  width: fit-content;
  margin-top: var(--space-2, 8px);
  padding: var(--space-2, 8px) var(--space-3, 12px);
  border: 1px solid color-mix(in srgb, var(--text) 12%, transparent);
  border-radius: var(--radius);
  corner-shape: var(--sunday-g2-corner, superellipse(2));
  background: var(--theme-main-background);
  color: color-mix(in srgb, var(--text) 72%, transparent);
  box-shadow: var(--shadow-sm);
  font-size: 12px;
  line-height: 1;
  will-change: transform, opacity;
}
.thread-history-cap-icon {
  flex: 0 0 auto;
  animation: thread-history-cap-spin 0.9s linear infinite;
  will-change: transform;
}

/* ── 子代理分屏 ──
   几何全部由壳层的 --main-right 推导：主聊天卡与输入栏一起变窄，子代理卡
   贴在让出来的右侧（见 workspace-shell.css 与 CoreSubAgentPane.vue）。 */
@keyframes thread-history-cap-spin {
  to { transform: rotate(360deg); }
}
@media (prefers-reduced-motion: reduce) {
  .thread-history-cap-icon {
    animation: none;
    will-change: auto;
  }
}

/* ── "回到最新" floating affordance ──
   Anchored to the bottom of the .thread scroll container via sticky
   positioning (the .workspace-main ancestor is itself position:fixed,
   so a fixed-positioned button would escape the content column). Stays
   below the composer (z-edge-trigger < z-composer) and follows the
   chat-area text color because the glass reveals the chat surface. */
.thread-jump-latest {
  --text: var(--theme-main-text);
  --optical-glass-overlay: transparent;
  position: sticky;
  /* user:“用渐隐而不是强制截断”+(让回到最新消息按钮留在淡出带之上，保持图标清晰)。 */
  bottom: max(var(--space-2, 8px), var(--thread-bottom-fade, 0px));
  justify-self: center;
  z-index: var(--z-edge-trigger, 35);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: var(--space-6, 32px);
  height: var(--space-6, 32px);
  padding: 0;
  overflow: hidden;
  isolation: isolate;
  border-radius: 50%;
  corner-shape: round;
  color: var(--text);
  cursor: pointer;
  transition:
    filter var(--dur-base) var(--ease-out),
    transform var(--dur-base) var(--ease-out);
}
.thread-jump-latest:hover {
  filter: brightness(1.015);
  transform: translateY(-1px);
}
.thread-jump-latest:active {
  transform: translateY(1px) scale(.98);
}
.thread-jump-latest:focus-visible {
  outline: 2px solid color-mix(in srgb, var(--text) 72%, transparent);
  outline-offset: 2px;
}
.thread-jump-latest-spinner {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 16px;
  height: 16px;
}
.thread-jump-latest-spinner svg {
  display: block;
}
/* enter from just below; leave by fading. Reduced-motion drops the slide. */
.thread-jump-latest-enter-active,
.thread-jump-latest-leave-active {
  transition: opacity .18s ease, transform .18s ease;
}
.thread-jump-latest-enter-from,
.thread-jump-latest-leave-to {
  opacity: 0;
  transform: translateY(8px);
}
@media (prefers-reduced-motion: reduce) {
  .thread-jump-latest,
  .thread-jump-latest:hover,
  .thread-jump-latest:active,
  .thread-jump-latest-enter-active,
  .thread-jump-latest-leave-active {
    transition: opacity .18s ease;
    transform: none;
  }
  .thread-jump-latest-enter-from,
  .thread-jump-latest-leave-to {
    transform: none;
  }
}

.core-personal-status-band { display: flex; justify-content: center; flex: 0 0 auto; min-width: 0; margin: 0 auto 8px; width: 100%; }
.core-project-heading { display: flex; align-items: center; gap: 8px; min-width: 0; flex: 1; }
.thread-header .core-project-context { margin: 0; flex: 0 1 auto; max-width: 24ch; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: color-mix(in srgb, var(--theme-main-text, currentColor) 68%, transparent); font-size: 12px; }
.thread-header .core-project-separator { margin: 0; flex: none; opacity: .4; }
.core-project-heading .core-session-title-editor { min-width: 0; flex: 1; }
 .library-surface .mobile-material-title { min-width: 0; }
/* Android: visual browsing defaults to a true two-column waterfall on phones.
   Document lists and explicit list mode retain their ordered row layout. */
@media (max-width: 640px) {
 .library-surface .materials-grid[data-materials-drag-surface] { column-width: auto; column-count: 2; column-gap: 10px; }
 .library-surface .material-card[data-material] { display: flex; flex-direction: column; margin-bottom: 10px; padding: 8px; border-radius: 18px; }
 .library-surface .plan-grid { display: block; columns: 2; column-gap: 10px; }
 .library-surface .plan-card { break-inside: avoid; margin-bottom: 10px; padding: 12px; border-radius: 18px; }
 .library-surface .card-menu-btn { opacity: 1; min-width: 36px; min-height: 36px; }
 .library-surface .material-card .material-check { opacity: 1; min-width: 32px; min-height: 32px; }
 .library-surface .material-card .mobile-material-title { display: flex; align-items: center; gap: 4px; order: 1; min-width: 0; }
 .library-surface .material-card .mobile-material-title .card-menu-btn { opacity: 1; position: static; flex: 0 0 36px; width: 36px; height: 36px; }
 .library-surface .material-card .material-name { min-width: 0; flex: 1; margin: 6px 0; white-space: normal; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow-wrap: anywhere; }
 .library-surface .material-card .material-meta { order: 2; min-width: 0; }
 .library-surface .material-card .material-meta-row { order: 3; }
 .library-surface .material-card .material-meta-row { flex-wrap: wrap; }
 .library-surface .material-card .material-rating { flex: 1 0 100%; justify-content: space-between; }
 .library-surface .material-card .material-rating-star { min-width: 23px; min-height: 26px; }
 .library-surface .material-tag-input { font-size: 13px; }
 .library-surface .material-meta-row { min-width: 0; }
}
@media (max-width: 300px) { .library-surface .materials-grid[data-materials-drag-surface], .library-surface .plan-grid { column-count: 1; } }

</style>
