import { computed, unref } from 'vue'

// user:“将大的前端文件拆分成小块”+(集中组装整版与分屏共用的页面数据、事件及实例引用)。
export function useCorePageBindings(context: {
  activeAppModeKey: any
  activeProjectId: any
  agentsContent: any
  agentsError: any
  agentsLoading: any
  agentsSaving: any
  allowAccessOutsideWorkdir: any
  appRuntime: any
  arrangeHeading: any
  arrangeRef: any
  availableModels: any
  availableProviders: any
  closeFullArea: any
  closeProjectSettings: any
  commandShellPlatform: any
  contentWidth: any
  createModel: any
  createModelGroup: any
  createModelWithProvider: any
  createProvider: any
  currentWorkRoot: any
  defaultPermissionPreset: any
  deleteModel: any
  deleteModelGroup: any
  deleteProvider: any
  density: any
  effectiveThemeMode: any
  handleCapabilitiesChanged: any
  jumpToSearchedMessage: any
  jumpToStudySearchHit: any
  lastWorkbenchEvent: any
  libraryHeading: any
  libraryRef: any
  libraryRefreshTick: any
  modelCatalogView: any
  modelGroups: any
  openDeviceConnection: () => void
  openDeviceDesktop: (device: import('./remoteSession').PairedDevice) => void
  requestedDeviceDesktop: import('vue').Ref<string>
  consumeDeviceDesktop: () => void
  openFileFromSearch: any
  openLibraryProjectFile: (path: string, scope: { workRoot: string; projectId?: string }) => Promise<void>
  openLibraryNoteAgent: (note: import('./noteAgentLaunch').NoteAgentLaunch) => Promise<void>
  openPluginsFromSearch: any
  openPluginsFromSettings: any
  openSessionFromSearch: any
  persistSettingsCatalog: any
  pluginsSection: any
  projectActionError: any
  projectActionLoading: any
  projectClient: any
  projectNameDraft: any
  projectSettingsRef: any
  projectSettingsSection: any
  projectSettingsSessionId: any
  refreshAgentsContent: any
  renameProject: any
  reopenOnboarding: any
  requestConfigOperation: any
  saveAgents: any
  searchCommands: any
  selectedProject: any
  selectedProjectId: any
  sessions: any
  setDefaultModel: any
  setModelGroupMembers: any
  settingsRef: any
  settingsSection: any
  settingsPairOnOpen: Readonly<{ value: boolean }>
  startPlanFromLibrary: any
  startPlanActionFromLibrary: any
  pickPlanImportFile: any

  theme: any
  themeMode: any
  themeSchedule: any
  transport: any
  uiPreferences: any
  updateAllowAccessOutsideWorkdir: any
  updateModel: any
  updateModelCatalogView: any
  updateModelGroup: any
  updatePermissionPreset: any
  updateProjectVisual: any
  updateProvider: any
  updateState: any
  uploadArtifactFiles: any
}) {
  const { activeAppModeKey, activeProjectId, agentsContent, agentsError, agentsLoading, agentsSaving, allowAccessOutsideWorkdir, appRuntime, arrangeHeading, arrangeRef, availableModels, availableProviders, closeFullArea, closeProjectSettings, commandShellPlatform, contentWidth, createModel, createModelGroup, createModelWithProvider, createProvider, currentWorkRoot, defaultPermissionPreset, deleteModel, deleteModelGroup, deleteProvider, density, effectiveThemeMode, handleCapabilitiesChanged, jumpToSearchedMessage, jumpToStudySearchHit, lastWorkbenchEvent, libraryHeading, libraryRef, libraryRefreshTick, modelCatalogView, modelGroups, openFileFromSearch, openLibraryProjectFile, openPluginsFromSearch, openPluginsFromSettings, openSessionFromSearch, persistSettingsCatalog, pickPlanImportFile, pluginsSection, projectActionError, projectActionLoading, projectClient, projectNameDraft, projectSettingsRef, projectSettingsSection, projectSettingsSessionId, refreshAgentsContent, renameProject, reopenOnboarding, requestConfigOperation, saveAgents, searchCommands, selectedProject, selectedProjectId, sessions, setDefaultModel, setModelGroupMembers, settingsRef, settingsSection, startPlanFromLibrary, startPlanActionFromLibrary, theme, themeMode, themeSchedule, transport, uiPreferences, updateAllowAccessOutsideWorkdir, updateModel, updateModelCatalogView, updateModelGroup, updatePermissionPreset, updateProjectVisual, updateProvider, updateState, uploadArtifactFiles } = context
  return computed<Record<string, Record<string, any>>>(() => ({

  arrange: {
    ref: (instance: unknown) => { arrangeRef.value = instance as typeof arrangeRef.value },
    'class': 'full-area-view',
    'bandActions': appRuntime.platform !== 'mobile',
    'mobile': appRuntime.platform === 'mobile',
    'workRoot': currentWorkRoot(),
    'requestRpc': unref(requestConfigOperation),
    'onBack': unref(closeFullArea),
    'onHeading': ($event: any) => { arrangeHeading.value = $event }
  },
  // user:“实现，先读现在的模型配置与管理的代码，尽可能复用，如果代码与需求不匹配，咋考虑新增功能”
  // +(调用台复用同一个配置 RPC 与当前项目；保存到资料库需要项目身份，所以项目一起传。)
  direct: {
    'class': 'full-area-view',
    'requestRpc': unref(requestConfigOperation),
    'projectId': activeProjectId.value ?? selectedProjectId.value,
    'workRoot': currentWorkRoot(),
  },
  search: {
    'class': 'full-area-view',
    'bandActions': appRuntime.platform !== 'mobile',
    'requestRpc': unref(requestConfigOperation),
    'sessions': unref(sessions),
    'onJump': unref(jumpToSearchedMessage),
    'activeModeId': unref(activeAppModeKey),
    'onStudyHit': unref(jumpToStudySearchHit),
    'theme': unref(theme),
    'onOpenSession': unref(openSessionFromSearch),
    'onOpenPlugins': unref(openPluginsFromSearch),
    'onOpenFile': unref(openFileFromSearch),
    'commands': unref(searchCommands),
    'onClose': unref(closeFullArea)
  },
  library: {
    ref: (instance: unknown) => { libraryRef.value = instance as typeof libraryRef.value },
    'class': 'full-area-view',
    'bandActions': appRuntime.platform !== 'mobile',
    'client': unref(projectClient),
    'projectId': activeProjectId.value ?? selectedProjectId.value,
    'workRoot': currentWorkRoot(),
    'transport': unref(transport),
    'requestRpc': unref(requestConfigOperation),
    'artifactSignal': unref(lastWorkbenchEvent),
    'uploadFiles': unref(uploadArtifactFiles),
    'openProjectFile': openLibraryProjectFile,
    'onNoteAgent': context.openLibraryNoteAgent,
    'refreshSignal': unref(libraryRefreshTick),
    'platform': appRuntime.platform,
    'onBack': unref(closeFullArea),
    'onStartPlan': unref(startPlanFromLibrary),
    'onPlanAction': unref(startPlanActionFromLibrary),
    'importPlanFile': unref(pickPlanImportFile),
    'onHeading': ($event: any) => { libraryHeading.value = $event }
  },
  settings: {
    openDeviceDesktop: context.openDeviceDesktop,
    ref: (instance: unknown) => { settingsRef.value = instance as typeof settingsRef.value },
    'class': 'full-area-view full-area-wide',
    'models': unref(availableModels),
    'providers': unref(availableProviders),
    'modelGroups': unref(modelGroups),
    'catalogView': unref(modelCatalogView),
    'section': unref(settingsSection),
    'activeSection': unref(settingsSection),
    'pairOnOpen': context.settingsPairOnOpen.value,
    'persistCatalog': unref(persistSettingsCatalog),
    'hideNav': appRuntime.platform !== 'mobile',
    'density': unref(density),
    'theme': unref(theme),
    'contentWidth': unref(contentWidth),
    'showRightPanelHeader': false,
    'themeMode': unref(themeMode),
    'themeSchedule': unref(themeSchedule),
    'effectiveThemeMode': unref(effectiveThemeMode),
    'permissionPreset': unref(defaultPermissionPreset),
    'allowAccessOutsideWorkdir': unref(allowAccessOutsideWorkdir),
    'commandShellPlatform': unref(commandShellPlatform),
    'requestRpc': unref(requestConfigOperation),
    // user:“放进设置-模型与供应商里面作为一个子功能”+(调用台跟着设置进来，保存到资料库仍要当前项目身份)。
    'projectId': activeProjectId.value ?? selectedProjectId.value,
    'workRoot': currentWorkRoot(),
    'updateState': unref(updateState),
    'onClose': unref(closeFullArea),
    'onSectionChange': ($event: any) => { settingsSection.value = $event },
    // user:“插件与远程收进设置”+(手机设置里给插件一个明确入口；桌面仍走左侧竖栏的插件页)。
    'onOpenPlugins': appRuntime.platform === 'mobile' ? openPluginsFromSettings : undefined,
    'onUpdate:density': uiPreferences.setDensity,
    'onUpdate:contentWidth': uiPreferences.setContentWidth,
    'onUpdate:themeMode': uiPreferences.setThemeMode,
    'onUpdate:themeSchedule': uiPreferences.setThemeSchedule,
    'onResetTheme': uiPreferences.resetTheme,
    'onApplyPreset': uiPreferences.applyThemePreset,
    'onUpdateStops': uiPreferences.updateThemeStops,
    'onUpdateAngle': uiPreferences.updateThemeAngle,
    'onUpdateOpacity': uiPreferences.updateThemeOpacity,
    'onUpdateTextColor': uiPreferences.updateThemeText,
    'onUpdateFillMode': uiPreferences.updateThemeFill,
    'onUpdateGlassLevel': uiPreferences.updateThemeGlass,
    'onUpdateImage': uiPreferences.updateThemeImage,
    'onUpdateImageFit': uiPreferences.updateThemeImageFit,
    'onUpdateProcessIconColor': uiPreferences.updateProcessIconColor,
    // user:“把配置落成全局 CSS 变量 + 根元素 data 属性”+(设置页只负责改配置；
    // 根元素上的 --ms-* 变量与 data-ms-* 属性由 useCoreUiPreferences 统一写入)。
    'messageStream': unref(uiPreferences.messageStream),
    'onUpdate:messageStream': uiPreferences.setMessageStream,
    'onResetMessageStream': uiPreferences.resetMessageStream,
    'onAddStop': uiPreferences.addStop,
    'onRemoveStop': uiPreferences.removeStop,
    'onSortStops': uiPreferences.sortStops,
    'onUpdatePermissionPreset': unref(updatePermissionPreset),
    'onUpdateAllowOutsideWorkdir': unref(updateAllowAccessOutsideWorkdir),
    'onCreateProvider': unref(createProvider),
    'onUpdateProvider': unref(updateProvider),
    'onDeleteProvider': unref(deleteProvider),
    'onCreateModel': unref(createModel),
    'onUpdateModel': unref(updateModel),
    'onDeleteModel': unref(deleteModel),
    'onSetDefaultModel': unref(setDefaultModel),
    'onUpdate:catalogView': unref(updateModelCatalogView),
    'onCreateModelGroup': unref(createModelGroup),
    'onUpdateModelGroup': unref(updateModelGroup),
    'onDeleteModelGroup': unref(deleteModelGroup),
    'onSetModelGroupMembers': unref(setModelGroupMembers),
    'onCreateModelWithProvider': unref(createModelWithProvider),
    'onReopenOnboarding': unref(reopenOnboarding)
  },
  plugins: {
    'class': 'full-area-view full-area-wide',
    'bandActions': appRuntime.platform !== 'mobile',
    'requestRpc': unref(requestConfigOperation),
    'transport': unref(transport),
    'theme': unref(theme),
    'initialSection': unref(pluginsSection),
    'activeSection': unref(pluginsSection),
    'hideNav': appRuntime.platform !== 'mobile',
    'onCapabilitiesChanged': unref(handleCapabilitiesChanged),
    'onSectionChange': ($event: any) => { pluginsSection.value = $event },
    'onClose': unref(closeFullArea)
  },
  'remote-desktop': {
    openDeviceConnection: context.openDeviceConnection,
    requestedDeviceId: unref(context.requestedDeviceDesktop),
    consumeDeviceRequest: context.consumeDeviceDesktop
  },
  account: {
    'class': 'full-area-view',
    // RemoteConnectionPanel 靠它区分「出码 / 扫码」；缺了手机就落回桌面分支、没有扫码键。
    'appRuntime': appRuntime,
    'bandActions': appRuntime.platform !== 'mobile',
    'theme': unref(theme)
  },
  project: {
    ref: (instance: unknown) => { projectSettingsRef.value = instance as typeof projectSettingsRef.value },
    'class': 'full-area-view full-area-wide',
    'project': {
            id: selectedProject.value?.id ?? '',
            name: selectedProject.value?.name ?? '',
            workRoot: selectedProject.value?.workRoot ?? '',
            iconKey: selectedProject.value?.iconKey ?? '',
            colorKey: selectedProject.value?.colorKey ?? '',
          },
    'sessionId': unref(projectSettingsSessionId),
    'theme': unref(theme),
    'requestRpc': unref(requestConfigOperation),
    'models': unref(availableModels),
    'projectNameDraft': unref(projectNameDraft),
    'agentsContent': unref(agentsContent),
    'agentsLoading': unref(agentsLoading),
    'agentsSaving': unref(agentsSaving),
    'persistAgents': unref(saveAgents),
    'persistName': unref(renameProject),
    'agentsError': unref(agentsError),
    'projectActionLoading': unref(projectActionLoading),
    'projectActionError': unref(projectActionError),
    'activeSection': unref(projectSettingsSection),
    'hideNav': appRuntime.platform !== 'mobile',
    'externalSectionNav': appRuntime.platform !== 'mobile',
    'onSectionChange': ($event: any) => { projectSettingsSection.value = $event },
    'onClose': unref(closeProjectSettings),
    'onRenameProject': unref(renameProject),
    'onUpdateProjectVisual': unref(updateProjectVisual),
    'onSaveAgents': unref(saveAgents),
    'onRefreshAgents': unref(refreshAgentsContent)
  }
}))
}
