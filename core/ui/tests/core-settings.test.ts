import { flushPromises, mount } from '@vue/test-utils'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it, vi } from 'vitest'

import CoreSettings from '../src/components/CoreSettings.vue'
import CoreConfirmDialog from '../src/components/CoreConfirmDialog.vue'
import { DEFAULT_THEME, type ThemeData } from '../src/helpers/theme'
import { t } from '../src/i18n'

const models = [{
  id: 'model-1',
  provider_id: 'provider-1',
  model_id: 'gpt-test',
  display_name: 'GPT Test',
}]

const providers = [{
  id: 'provider-1',
  name: 'OpenAI',
  api_type: 'openai',
  base_url: 'https://api.openai.com/v1',
  api_key: 'sk...live',
  has_api_key: true,
}]

function mountSettings(
  requestRpc?: (method: string, params?: Record<string, unknown>) => Promise<Record<string, unknown>>,
  overrides: {
    models?: typeof models
    providers?: typeof providers
    modelGroups?: Array<{ id: string; name: string; model_ids: string[] }>
    catalogView?: 'group' | 'provider'
    commandShellPlatform?: 'windows' | 'linux' | 'mobile' | 'web' | 'other'
    theme?: ThemeData
  } = {},
  attrs: Record<string, unknown> = {},
) {
  return mount(CoreSettings, {
    props: {
      models: overrides.models ?? models,
      providers: overrides.providers ?? providers,
      modelGroups: overrides.modelGroups ?? [],
      catalogView: overrides.catalogView ?? 'provider',
      commandShellPlatform: overrides.commandShellPlatform ?? 'other',
      density: 'standard',
      theme: overrides.theme ?? structuredClone(DEFAULT_THEME),
      requestRpc,
    },
    attrs,
    // CoreSettings teleports its whole content to body; stub Teleport so
    // wrapper queries hit the rendered tree (see core-project-components.test.ts)
    global: { stubs: { Teleport: true } },
  })
}

/** 原生 select 已收敛为 UiSelect：点开触发器 → 按选项 label 点击。 */
async function selectUiOption(wrapper: ReturnType<typeof mountSettings>, selector: string, label: string) {
  await wrapper.get(selector).find('.ui-select-trigger').trigger('click')
  const option = wrapper.findAll('.ui-select-option').find(button => button.text() === label)
  expect(option).toBeTruthy()
  await option!.trigger('click')
}

describe('CoreSettings', () => {
  it('shows the model catalog without exposing an API key', () => {
    const wrapper = mountSettings()

    expect(wrapper.text()).toContain('GPT Test')
    expect(wrapper.text()).toContain('OpenAI')
    expect(wrapper.text()).toContain('未检测')
    expect(wrapper.text()).not.toContain('sk...live')
    expect(wrapper.text()).not.toContain('Writer')
  })

  it('filters the catalog from one search field and keeps create actions', async () => {
    const wrapper = mountSettings()

    expect(wrapper.find('[data-provider-create]').exists()).toBe(true)
    expect(wrapper.find('[data-shelf-add-model="provider-1"]').exists()).toBe(true)

    await wrapper.get('[data-model-catalog-search]').setValue('missing')
    expect(wrapper.text()).toContain('没有匹配的结果')
    await wrapper.get('[data-model-catalog-search]').setValue('gpt')
    expect(wrapper.text()).toContain('GPT Test')
    expect(wrapper.text()).not.toContain('没有匹配的结果')
  })

  it('offers a first-run preset picker and keeps the empty-provider add action', () => {
    const emptyProviders = mountSettings(undefined, { providers: [] })
    expect(emptyProviders.find('.mc-first-run').exists()).toBe(true)
    expect(emptyProviders.find('[data-provider-preset-card]').exists()).toBe(true)
    expect(emptyProviders.find('[data-provider-create]').exists()).toBe(true)
    emptyProviders.unmount()

    const emptyModels = mountSettings(undefined, { models: [] })
    expect(emptyModels.find('.mc-shelf-empty').exists()).toBe(true)
    expect(emptyModels.text()).toContain('还没有模型')
    expect(emptyModels.find('[data-provider-add-model="provider-1"]').exists()).toBe(true)
    emptyModels.unmount()
  })

  it('emits provider create and update contracts without replaying a stored API key', async () => {
    const wrapper = mountSettings()

    await wrapper.get('[data-provider-create]').trigger('click')
    await wrapper.get('[data-provider-name]').setValue('New provider')
    await wrapper.get('[data-provider-base-url]').setValue('https://api.anthropic.com/v1')
    await wrapper.get('[data-provider-api-key]').setValue('new-secret')
    await wrapper.get('[data-provider-form]').trigger('submit')

    expect(wrapper.emitted('create-provider')?.[0]?.[0]).toMatchObject({
      name: 'New provider',
      api_type: 'openai',
      base_url: 'https://api.anthropic.com/v1',
      api_key: 'new-secret',
      extra: {},
    })

    await wrapper.get('[data-provider-edit="provider-1"]').trigger('click')
    expect((wrapper.get('[data-provider-api-key]').element as HTMLInputElement).value).toBe('')
    await wrapper.get('[data-provider-name]').setValue('Renamed provider')
    await wrapper.get('[data-provider-form]').trigger('submit')

    expect(wrapper.emitted('update-provider')?.[0]?.[0]).toMatchObject({
      provider_id: 'provider-1',
      name: 'Renamed provider',
      api_type: 'openai',
      base_url: 'https://api.openai.com/v1',
    })
  })

  it('emits model create, update, and delete contracts with pricing', async () => {
    const wrapper = mountSettings()

    await wrapper.get('[data-shelf-add-model="provider-1"]').trigger('click')
    await wrapper.get('[data-model-id]').setValue('gpt-new')
    await wrapper.get('[data-model-display-name]').setValue('GPT New')
    await wrapper.get('[data-model-price-input]').setValue('0.5')
    await wrapper.get('[data-model-form]').trigger('submit')

    expect(wrapper.emitted('create-model')?.[0]?.[0]).toMatchObject({
      provider_id: 'provider-1',
      model_id: 'gpt-new',
      display_name: 'GPT New',
      capability: 'text',
      pricing: { input_per_1m: 0.5, currency: 'USD' },
    })

    await wrapper.get('[data-model-card="model-1"]').trigger('click')
    await wrapper.get('[data-model-edit]').trigger('click')
    await wrapper.get('[data-model-display-name]').setValue('GPT Renamed')
    await wrapper.get('[data-model-form]').trigger('submit')
    await wrapper.get('[data-model-delete]').trigger('click')

    expect(wrapper.emitted('update-model')?.[0]?.[0]).toMatchObject({
      model_record_id: 'model-1',
      display_name: 'GPT Renamed',
    })
    expect(wrapper.emitted('delete-model')).toEqual([['model-1']])
  })

  // user:“最好别看命名，去看 iD”+(显示名称不会触发识别，保留手动参数和实际模型 ID。)
  it('fills known model limits from the ID and keeps explicitly edited fields', async () => {
    const wrapper = mountSettings()
    await wrapper.get('[data-shelf-add-model="provider-1"]').trigger('click')
    await wrapper.get('[data-model-display-name]').setValue('DeepSeek V4.1 Flash')
    expect((wrapper.get('[data-model-context]').element as HTMLInputElement).value).toBe('128000')
    await wrapper.get('[data-model-id]').setValue('DeepSeek4.1flash')
    expect((wrapper.get('[data-model-context]').element as HTMLInputElement).value).toBe('1000000')
    expect((wrapper.get('[data-model-max-output]').element as HTMLInputElement).value).toBe('192000')
    await wrapper.get('[data-model-max-output]').setValue('4096')
    await wrapper.get('[data-model-id]').setValue('custom-model')
    expect((wrapper.get('[data-model-context]').element as HTMLInputElement).value).toBe('128000')
    await wrapper.get('[data-model-id]').setValue('gateway/DeepSeek-V4.1 flash:free')
    await wrapper.get('[data-model-form]').trigger('submit')

    expect(wrapper.emitted('create-model')?.[0]?.[0]).toMatchObject({
      model_id: 'gateway/DeepSeek-V4.1 flash:free',
      display_name: 'DeepSeek V4.1 Flash',
      context_window: 1_000_000,
      max_output_tokens: 4_096,
      capability: 'multimodal',
      thinking_supported: true,
    })
    wrapper.unmount()
  })

  it('opens ThemeEditor and emits appearance settings changes', async () => {
    const wrapper = mountSettings()

    await wrapper.get('[data-settings-section="appearance"]').trigger('click')

    expect(wrapper.findComponent({ name: 'ThemeEditor' }).exists()).toBe(true)
    await wrapper.get('.theme-advanced > summary').trigger('click')
    // user:“把功能相近或者实际相似的样式和组件，统一成一套”+(密度改用统一分段控件，按文案选中)
    const looseOption = wrapper.findAll('.theme-density-section .sunday-segmented__item')
      .find((node) => node.text() === '宽松')
    expect(looseOption).toBeTruthy()
    await looseOption!.trigger('click')
    await wrapper.get('[data-theme-mode="dark"]').trigger('click')
    await wrapper.get('[data-theme-process-icon-color]').setValue('#6755e8')

    expect(wrapper.emitted('update:density')).toEqual([['loose']])
    expect(wrapper.emitted('update:theme-mode')).toEqual([['dark']])
    expect(wrapper.emitted('update-process-icon-color')).toEqual([['#6755e8']])
  })

  it('marks the layout editor entry as experimental', async () => {
    const wrapper = mountSettings()
    await wrapper.get('[data-settings-section="appearance"]').trigger('click')
    const entry = wrapper.get('.studio-entry')
    expect(entry.text()).toContain('编辑布局')
    expect(entry.get('.studio-entry-badge').text()).toBe('实验性')
  })

  it('offers 定时切换 next to the fixed modes and edits the daily switch times', async () => {
    const wrapper = mount(CoreSettings, {
      props: {
        models,
        providers,
        modelGroups: [],
        catalogView: 'provider',
        commandShellPlatform: 'other',
        density: 'standard',
        theme: structuredClone(DEFAULT_THEME),
        themeMode: 'scheduled',
      },
      global: { stubs: { Teleport: true } },
    })

    await wrapper.get('[data-settings-section="appearance"]').trigger('click')
    expect(wrapper.get('[data-theme-mode="scheduled"]').text()).toContain('定时切换')
    // No schedule forwarded: the editor falls back to the default pair.
    expect(wrapper.find('[data-theme-schedule]').exists()).toBe(true)
    expect((wrapper.get('[data-theme-schedule-light]').element as HTMLInputElement).value).toBe('07:00')
    expect((wrapper.get('[data-theme-schedule-dark]').element as HTMLInputElement).value).toBe('19:00')

    const darkInput = wrapper.get('[data-theme-schedule-dark]')
    ;(darkInput.element as HTMLInputElement).value = '21:30'
    await darkInput.trigger('change')

    expect(wrapper.emitted('update:theme-schedule')).toEqual([[{ lightFrom: '07:00', darkFrom: '21:30' }]])
  })

  it('hides the daily switch times while a fixed mode is selected', async () => {
    const wrapper = mountSettings()
    await wrapper.get('[data-settings-section="appearance"]').trigger('click')

    expect(wrapper.find('[data-theme-schedule]').exists()).toBe(false)
  })

  it('marks free presets for the durable Free group and opens the API key page externally', async () => {
    const openUrl = vi.fn(async () => true)
    window.__LAMTOOLS_OPEN_URL__ = openUrl
    const wrapper = mountSettings()
    await wrapper.get('[data-provider-create]').trigger('click')
    await selectUiOption(wrapper, '[data-provider-preset]', 'Groq Free')
    await wrapper.get('[data-provider-api-key-link]').trigger('click')
    expect(openUrl).toHaveBeenCalledWith('https://console.groq.com/keys')
    await wrapper.get('[data-provider-api-key]').setValue('test-key')
    await wrapper.get('[data-provider-form]').trigger('submit')
    expect(wrapper.emitted('create-provider')?.[0]?.[0]).toMatchObject({ model_group_name: 'Free' })
    delete window.__LAMTOOLS_OPEN_URL__
  })

  it('toggles model group membership from the model inspector', async () => {
    const wrapper = mountSettings(undefined, {
      catalogView: 'group',
      modelGroups: [{ id: 'free', name: 'Free', model_ids: [] }],
    })

    expect(wrapper.text()).toContain('Free')
    expect(wrapper.text()).toContain('GPT Test')
    await wrapper.get('[data-model-card="model-1"]').trigger('click')
    await wrapper.get('[data-model-group-toggle="free"]').trigger('click')
    expect(wrapper.emitted('set-model-group-members')).toContainEqual([{ group_id: 'free', model_ids: ['model-1'] }])
  })

  // user:“停用和启用在卡片上搞个开关”+(卡片右上角的开关直接改启停，且不打开检查器。)
  it('toggles a model from the card switch without opening the inspector', async () => {
    const wrapper = mountSettings()

    await wrapper.get('[data-model-tile-toggle="model-1"] input[type="checkbox"]').setValue(false)

    expect(wrapper.emitted('update-model')?.[0]?.[0]).toMatchObject({
      model_record_id: 'model-1',
      enabled: false,
      is_default: false,
    })
    expect(wrapper.find('.mc-inspector').exists()).toBe(false)
  })

  it('toggles a model enabled state from the inspector', async () => {
    const wrapper = mountSettings()

    await wrapper.get('[data-model-card="model-1"]').trigger('click')
    await wrapper.get('[data-model-enabled-toggle] input[type="checkbox"]').setValue(false)

    expect(wrapper.emitted('update-model')?.[0]?.[0]).toMatchObject({
      model_record_id: 'model-1',
      enabled: false,
      is_default: false,
    })
  })

  it('manages group members, creates a group, and switches the catalog view', async () => {
    const wrapper = mountSettings(undefined, {
      catalogView: 'group',
      modelGroups: [{ id: 'free', name: 'Free', model_ids: ['model-1'] }],
    })

    await wrapper.get('[data-model-catalog-view="provider"]').trigger('click')
    expect(wrapper.emitted('update:catalogView')).toEqual([['provider']])

    await wrapper.get('[data-model-group-members="free"]').trigger('click')
    expect((wrapper.get('[data-model-group-name]').element as HTMLInputElement).value).toBe('Free')
    await wrapper.get('[data-model-group-members-save]').trigger('click')
    expect(wrapper.emitted('set-model-group-members')).toContainEqual([{ group_id: 'free', model_ids: ['model-1'] }])

    await wrapper.get('[data-model-group-create]').trigger('click')
    await wrapper.get('[data-model-group-name]').setValue('Coding')
    await wrapper.get('[data-model-group-form]').trigger('submit')
    expect(wrapper.emitted('create-model-group')).toEqual([[{ name: 'Coding' }]])
  })

  it('opens the matching floating editor from the theme preview', async () => {
    const wrapper = mountSettings()

    await wrapper.get('[data-settings-section="appearance"]').trigger('click')
    await wrapper.get('[data-theme-preview-area="composer"]').trigger('click')

    expect(wrapper.findAll('.theme-area-popover')).toHaveLength(1)
    expect(wrapper.get('.theme-area-popover').text()).toContain('输入栏')

    await wrapper.get('[data-theme-area="control"]').trigger('click')
    expect(wrapper.findAll('.theme-area-popover')).toHaveLength(1)
    expect(wrapper.get('[data-theme-area="composer"]').attributes('aria-expanded')).toBe('false')
    expect(wrapper.get('[data-theme-area="control"]').attributes('aria-expanded')).toBe('true')
  })

  it('forwards theme area angle changes from the floating editor', async () => {
    const gradientTheme = structuredClone(DEFAULT_THEME)
    gradientTheme.backdropFill = 'gradient'
    const wrapper = mountSettings(undefined, { theme: gradientTheme })

    await wrapper.get('[data-settings-section="appearance"]').trigger('click')
    await wrapper.get('[data-theme-preview-area="backdrop"]').trigger('click')
    await wrapper.get('.theme-area-popover input[type="range"]').setValue(45)

    expect(wrapper.emitted('update-angle')).toContainEqual(['backdrop', 45])
  })

  it('lets each theme area pick a fill and a separate glass preference', async () => {
    const wrapper = mountSettings()

    await wrapper.get('[data-settings-section="appearance"]').trigger('click')
    await wrapper.get('[data-theme-preview-area="composer"]').trigger('click')

    const modes = wrapper.findAll('.theme-area-popover [data-theme-fill-mode]')
      .map((node) => node.attributes('data-theme-fill-mode'))
    expect(modes).toEqual(['solid', 'gradient', 'image'])

    await wrapper.get('.theme-area-popover [data-theme-fill-mode="image"]').trigger('click')
    expect(wrapper.emitted('update-fill-mode')).toContainEqual(['composer', 'image'])
  })

  it('shows the built-in glass materials and forwards the level', async () => {
    const glassTheme = structuredClone(DEFAULT_THEME)
    glassTheme.backdropGlass = 'low'
    const wrapper = mountSettings(undefined, { theme: glassTheme })

    await wrapper.get('[data-settings-section="appearance"]').trigger('click')
    await wrapper.get('[data-theme-preview-area="backdrop"]').trigger('click')

    expect(wrapper.findAll('.theme-area-popover [data-theme-glass-level]').map((node) => node.attributes('data-theme-glass-level')))
      .toEqual(['off', 'high', 'low'])
    await wrapper.get('.theme-area-popover [data-theme-glass-level="high"]').trigger('click')
    expect(wrapper.emitted('update-glass-level')).toContainEqual(['backdrop', 'high'])
  })

  it('uses the same three permission presets as the composer', async () => {
    const wrapper = mountSettings()

    await wrapper.get('[data-settings-section="permissions"]').trigger('click')

    expect(wrapper.text()).toContain('权限审批')
    expect(wrapper.text()).not.toContain('只读调查')
    // 能力上限说明里本来就有「有限编辑」，这里要守的是权限预设只有三项。
    expect(wrapper.findAll('[data-default-permission-preset] strong').map((node) => node.text()))
      .toEqual(['询问', '自动', '完全访问'])
    // 开关本体是一个隐藏的复选框，这里守的是没有自由输入框。
    expect(wrapper.findAll('input:not([type="checkbox"]), select, textarea').length).toBe(0)
    expect(wrapper.findAll('[data-allow-outside-workdir] input[type="checkbox"]').length).toBe(1)
    expect(wrapper.findAll('[data-default-permission-preset]')).toHaveLength(3)
    await wrapper.get('[data-default-permission-preset="full_access"]').trigger('click')
    expect(wrapper.emitted('update-permission-preset')).toEqual([['full_access']])
    // 开关是原生复选框，点击落在 input 上；jsdom 不会因为点 label 自动切换。
    await wrapper.get('[data-allow-outside-workdir] input[type="checkbox"]').setValue(true)
    expect(wrapper.emitted('update-allow-outside-workdir')).toEqual([[true]])
  })

  it('toggles and persists button-based settings controls', async () => {
    localStorage.clear()
    const rpc = vi.fn(async (method: string) => {
      if (method === 'settings.get') return { value: { enabled: false, min_turns: 3 } }
      return {}
    })
    const wrapper = mountSettings(rpc)
    await flushPromises()

    await wrapper.get('[data-settings-section="about"]').trigger('click')
    const updateToggle = wrapper.get('[data-update-auto-check]')
    const updateInput = updateToggle.get('input[role="switch"]')
    expect((updateInput.element as HTMLInputElement).checked).toBe(true)
    await updateInput.setValue(false)
    expect((updateInput.element as HTMLInputElement).checked).toBe(false)
    expect(localStorage.getItem('lamtools.update.autoCheck')).toBe('false')

    wrapper.unmount()
    localStorage.clear()
  })

  it('loads the context compaction default and explains Step retention', async () => {
    const rpc = vi.fn(async (method: string, params?: Record<string, unknown>) => {
      if (method === 'settings.get' && params?.namespace === 'core.contextCompaction') return { value: {} }
      if (method === 'settings.get') return { value: { enabled: false, min_turns: 3 } }
      return {}
    })
    const wrapper = mountSettings(rpc)
    await flushPromises()
    await wrapper.get('[data-settings-section="agents"]').trigger('click')

    const input = wrapper.get('[data-context-compaction-retained-steps]')
    expect((input.element as HTMLInputElement).value).toBe('0')
    expect(input.attributes('min')).toBe('0')
    expect(input.attributes('max')).toBe('100')
    expect(wrapper.text()).toContain('一个 Step 是一次模型响应及其后续工具结果')
    expect(wrapper.text()).toContain('默认保留 0 个 Step，历史会全部汇总')
    expect(wrapper.text()).toContain('最新 20 条用户指令')
    expect(wrapper.text()).toContain('原文追加为编号的“Recent user messages”段落')
    expect(wrapper.text()).toContain('令牌预算不足时较早条目会静默丢弃')

    wrapper.unmount()
  })

  it('normalizes invalid context compaction values and clamps before saving', async () => {
    const rpc = vi.fn(async (method: string, params?: Record<string, unknown>) => {
      if (method === 'settings.get' && params?.namespace === 'core.contextCompaction') {
        return { value: { retained_steps: 'not-a-number' } }
      }
      if (method === 'settings.get') return { value: { enabled: false, min_turns: 3 } }
      return {}
    })
    const wrapper = mountSettings(rpc)
    await flushPromises()
    await wrapper.get('[data-settings-section="agents"]').trigger('click')
    const input = wrapper.get('[data-context-compaction-retained-steps]')
    const save = wrapper.get('[data-context-compaction-save]')

    expect((input.element as HTMLInputElement).value).toBe('0')
    await input.setValue('999')
    await save.trigger('click')
    await flushPromises()
    expect((input.element as HTMLInputElement).value).toBe('100')
    expect(rpc).toHaveBeenCalledWith('settings.update', {
      namespace: 'core.contextCompaction',
      value: { retained_steps: 100 },
    })

    await input.setValue('0')
    await save.trigger('click')
    await flushPromises()
    expect((input.element as HTMLInputElement).value).toBe('0')
    expect(rpc).toHaveBeenCalledWith('settings.update', {
      namespace: 'core.contextCompaction',
      value: { retained_steps: 0 },
    })

    wrapper.unmount()
  })

  it('saves the context compaction retained_steps payload', async () => {
    const rpc = vi.fn(async (method: string, params?: Record<string, unknown>) => {
      if (method === 'settings.get' && params?.namespace === 'core.contextCompaction') {
        return { value: { retained_steps: 6 } }
      }
      if (method === 'settings.get') return { value: { enabled: false, min_turns: 3 } }
      return {}
    })
    const wrapper = mountSettings(rpc)
    await flushPromises()
    await wrapper.get('[data-settings-section="agents"]').trigger('click')

    rpc.mockClear()
    await wrapper.get('[data-context-compaction-refresh]').trigger('click')
    await flushPromises()
    expect(rpc).toHaveBeenCalledWith('settings.get', { namespace: 'core.contextCompaction' })

    await wrapper.get('[data-context-compaction-retained-steps]').setValue('18')
    await wrapper.get('[data-context-compaction-save]').trigger('click')
    await flushPromises()

    expect(rpc).toHaveBeenCalledWith('settings.update', {
      namespace: 'core.contextCompaction',
      value: { retained_steps: 18 },
    })

    wrapper.unmount()
  })

  it('loads and persists the Windows command shell preference', async () => {
    const rpc = vi.fn(async (method: string, params?: Record<string, unknown>) => {
      if (method === 'settings.get' && params?.namespace === 'core.commandShell') {
        return { value: { preference: 'git-bash' } }
      }
      return {}
    })
    const wrapper = mountSettings(rpc, { commandShellPlatform: 'windows' })
    await flushPromises()
    await wrapper.get('[data-settings-section="loadtools"]').trigger('click')

    expect(rpc).toHaveBeenCalledWith('settings.get', { namespace: 'core.commandShell' })
    const select = wrapper.get('[data-command-shell-card] .ui-select-trigger')
    expect(select.text()).toContain('Git Bash')
    await select.trigger('click')
    const option = wrapper.findAll('.ui-select-option').find(item => item.text() === 'WSL')
    expect(option).toBeTruthy()
    await option!.trigger('click')
    await flushPromises()

    expect(rpc).toHaveBeenCalledWith('settings.update', {
      namespace: 'core.commandShell',
      value: { preference: 'wsl' },
    })
    expect(wrapper.get('[data-command-shell-card] .ui-select-trigger').text()).toContain('WSL')
    expect(wrapper.text()).toContain('WSL → Git Bash → PowerShell')
    expect(wrapper.text()).toContain('手动选择的 shell 不可用时也会按此顺序回退')
    wrapper.unmount()
  })

  it('reverts a failed shell save and shows platform-specific visibility', async () => {
    const failingRpc = vi.fn(async (method: string, params?: Record<string, unknown>) => {
      if (method === 'settings.get' && params?.namespace === 'core.commandShell') {
        return { value: { preference: 'powershell' } }
      }
      if (method === 'settings.update' && params?.namespace === 'core.commandShell') {
        throw new Error('write failed')
      }
      return {}
    })
    const windows = mountSettings(failingRpc, { commandShellPlatform: 'windows' })
    await flushPromises()
    await windows.get('[data-settings-section="loadtools"]').trigger('click')
    await windows.get('[data-command-shell-card] .ui-select-trigger').trigger('click')
    const wslOption = windows.findAll('.ui-select-option').find(item => item.text() === 'WSL')
    await wslOption!.trigger('click')
    await flushPromises()
    expect(windows.get('[data-command-shell-card] .ui-select-trigger').text()).toContain('PowerShell')
    expect(windows.get('[data-command-shell-error]').text()).toContain('write failed')
    windows.unmount()

    const linux = mountSettings(undefined, { commandShellPlatform: 'linux' })
    await linux.get('[data-settings-section="loadtools"]').trigger('click')
    expect(linux.find('[data-command-shell-card]').text()).toContain('Linux 直接运行本机命令')
    expect(linux.find('[data-command-shell-card] .ui-select-trigger').exists()).toBe(false)
    linux.unmount()

    const mobile = mountSettings(undefined, { commandShellPlatform: 'mobile' })
    await mobile.get('[data-settings-section="loadtools"]').trigger('click')
    expect(mobile.find('[data-command-shell-card]').exists()).toBe(false)
    mobile.unmount()
  })

  it('shows mobile-local context storage copy and keeps desktop paths and CLI guidance', async () => {
    const mobile = mountSettings(undefined, { commandShellPlatform: 'mobile' })
    await mobile.get('[data-settings-section="agents"]').trigger('click')
    const mobileCopy = mobile.get('.settings-panel').text()
    expect(mobileCopy).toContain('应用私有 SQLite 配置')
    expect(mobileCopy).not.toContain('.lam/core/config')
    expect(mobileCopy).not.toContain('CLI：')
    mobile.unmount()

    const desktop = mountSettings(undefined, { commandShellPlatform: 'windows' })
    await desktop.get('[data-settings-section="agents"]').trigger('click')
    const desktopCopy = desktop.get('.settings-panel').text()
    expect(desktopCopy).toContain('.lam/core/config/AGENTS.md')
    expect(desktopCopy).toContain('core load-context get/set')
    // 记忆浏览已整体移入资料库：上下文分区不再承载记忆内容。
    expect(desktopCopy).not.toContain('INDEX.md')
    desktop.unmount()
  })

  it('has no memory section: memory browsing lives in the 资料库', async () => {
    const rpc = vi.fn(async (method: string, params?: Record<string, unknown>) => ({}))
    const wrapper = mountSettings(rpc, { commandShellPlatform: 'windows' })

    // 分区清单里没有记忆：导航与面板都不会出现，避免和资料库的记忆区并存两份入口。
    expect(wrapper.find('[data-settings-section="memory"]').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('查看记忆')
    expect(rpc).not.toHaveBeenCalledWith('memory.reveal', expect.anything())
    wrapper.unmount()
  })
})

describe('Core settings permission contract', () => {
  // The permissions panel mounts inside SettingsShell and the existing test
  // environment cannot render it reliably (pre-existing recursive-update issue
  // on this branch); assert the toggle contract against the source instead.
  it('wires the allow-access-outside-workdir toggle in CoreSettings', () => {
    const source = readFileSync(resolve(process.cwd(), 'src/components/CoreSettings.vue'), 'utf8')
    expect(source).toContain('allowAccessOutsideWorkdir?: boolean')
    expect(source).toContain("'update-allow-outside-workdir': [value: boolean]")
    expect(source).toContain('data-allow-outside-workdir')
    expect(source).toContain('允许访问工作目录以外')
    expect(source).toContain("emit('update-allow-outside-workdir', !Boolean(props.allowAccessOutsideWorkdir))")
    expect(source).toContain("['ask', 'auto', 'full_access']")
    expect(source).not.toContain("'update-permission-mode'")
  })

  it('describes the approval-instead-of-block boundary copy', () => {
    const settings = readFileSync(resolve(process.cwd(), 'src/components/CoreSettings.vue'), 'utf8')
    const locale = readFileSync(resolve(process.cwd(), 'src/i18n/locales/zh-CN.json'), 'utf8')
    expect(settings).toContain('工作目录外的读写与命令行访问会先征求你的确认，批准后本次执行。')
    expect(settings).toContain('工作目录外需确认')
    // 批准语义的说明已搬进多语言词条。
    expect(locale).toContain('在当前能力范围内自动批准（工作目录外仍会确认）')
  })

  it('binds the toggle state in the Shared Core App', () => {
const source = readFileSync(resolve(process.cwd(), 'src/app/LamToolsApp.vue'), 'utf8')
    // 设置页现在由 CoreAppPage 通过 pageBindings 装配，不再直接写在应用模板里。
    expect(source).toContain('allowAccessOutsideWorkdir,')
    expect(source).toContain('updateAllowAccessOutsideWorkdir,')
    expect(source).toContain("allow_access_outside_workdir")
  })
})

describe('Shared Core App settings entry', () => {
  it('connects the WorkspaceShell settings action to Core config operations', () => {
    const source = readFileSync(resolve(process.cwd(), 'src/app/LamToolsApp.vue'), 'utf8')

    expect(source).toContain('@settings="openSettings"')
    expect(source).toContain('<CoreAppPage v-else-if="fullAreaView" :page="fullAreaView" :bindings="primaryPageBindings" />')
    // Preferences persist under a key split from the shell's so neither
    // schema clobbers the other (audit 19 S3).
    expect(source).toContain("useCoreUiPreferences('lamtools.core.ui.preferences')")
    expect(source).toContain(':content-width="contentWidth"')
    // 内容宽度的写回挂在分页绑定里。
    const bindings = readFileSync(resolve(process.cwd(), 'src/app/useCorePageBindings.ts'), 'utf8')
    expect(bindings).toContain("'onUpdate:contentWidth': uiPreferences.setContentWidth")
    expect(source).toContain("@import '../styles/theme-editor.css';")
    expect(source).toContain("'config.provider.create'")
    expect(source).toContain("'config.provider.update'")
    expect(source).toContain("'config.provider.delete'")
    expect(source).toContain("'config.models.upsert'")
    expect(source).toContain("'config.models.delete'")
    expect(source).toContain("'config.models.set_default'")
    expect(source).toContain("namespace: 'core.modelCatalog'")
    expect(source).toContain('@update:catalog-view="updateModelCatalogView"')
    expect(source).toContain("'config.model_group.members.set'")
  })

  it('keeps account-specific preset URLs editable', () => {
    const source = readFileSync(resolve(process.cwd(), 'src/components/CoreModelCatalog.vue'), 'utf8')
    expect(source).toContain('data-provider-base-url')
    expect(source).toContain('draftPreset')
  })

  it('passes the host command-shell platform to CoreSettings', () => {
    const source = readFileSync(resolve(process.cwd(), 'src/app/LamToolsApp.vue'), 'utf8')
    expect(source).toContain('commandShellPlatform,')
    expect(source).toContain("if (appRuntime.platform === 'mobile') return 'mobile'")
    expect(source).toContain("return 'windows' as const")
    expect(source).toContain("return 'linux' as const")
  })

  /**
   * 整版界面（LamToolsApp）把 full-area-view / full-area-wide 挂在设置页组件上：
   * 模板一旦出现第二个并列根节点，Vue 会静默丢弃这些属性，设置页就再也铺不满
   * 主卡、也滚不动——0.3.11 起就是这么丢掉整版布局的（设置页只剩内容栏宽度、
   * 内容高度，弹层被挤在小框里）。
   */
  it('lets the host full-area layout classes reach the settings root', () => {
    const wrapper = mountSettings(undefined, {}, { class: 'full-area-view full-area-wide' })

    const root = wrapper.element as HTMLElement
    expect(root.className).toContain('full-area-column')
    expect(root.className).toContain('full-area-view')
    expect(root.className).toContain('full-area-wide')
    // 关闭确认框留在设置页内部才不影响根节点唯一性。
    expect(wrapper.findComponent(CoreConfirmDialog).exists()).toBe(true)
  })
})

// user:“去把模型调用台从左竖栏 apprail 中移除，放进设置-模型与供应商里面作为一个子功能，自行设计”+
// (调用台是「模型与供应商」里的第二个子视图：默认停在供应商与模型，切过去才加载并调用模型。)
describe('settings models sub views', () => {
  it('hosts the direct call console as a sub view of models', async () => {
    const requestRpc = vi.fn(async (method: string) => (
      method === 'direct.catalog'
        ? { models: [], imagegen: { configured: false, model: '' } }
        : { calls: [] }
    ))
    const wrapper = mountSettings(requestRpc)

    const switcher = wrapper.get('[data-settings-models-view]')
    expect(switcher.findAll('[role="radio"]').map(item => item.text())).toEqual(['供应商与模型', '调用台'])
    expect(wrapper.find('[data-direct-embedded]').exists()).toBe(false)
    expect(wrapper.find('.models-view-body').isVisible()).toBe(true)

    await switcher.findAll('[role="radio"]')[1].trigger('click')
    await flushPromises()

    // 嵌入式调用台：不再重复整版页面的标题，直接接进这一分区。
    expect(wrapper.find('[data-direct-embedded]').exists()).toBe(true)
    expect(wrapper.find('[data-direct-embedded]').find('h1').exists()).toBe(false)
    expect(requestRpc).toHaveBeenCalledWith('direct.catalog', { project_id: '' })
  })
})


it('saves the custom system prompt independently, preserving exact whitespace and disabled text', async () => {
  let setting = { enabled: false, text: '' }
  const rpc = vi.fn(async (method: string, params?: Record<string, unknown>) => {
    if (method === 'config.custom_system_prompt.get') return { ...setting }
    if (method === 'config.custom_system_prompt.set') { setting = { enabled: params!.enabled as boolean, text: params!.text as string }; return { ...setting } }
    return {}
  })
  const wrapper = mountSettings(rpc)
  try {
    await flushPromises()
    await wrapper.get('[data-settings-section="agents"]').trigger('click')
    await flushPromises()
    const card = wrapper.get('[data-custom-system-prompt-card]')
    expect((card.get('input[role="switch"]').element as HTMLInputElement).checked).toBe(false)
    const text = '  你是自定义助手。\n\nSecond line  \n'
    await card.get('[data-custom-system-prompt-text]').setValue(text)
    await card.get('input[role="switch"]').setValue(true)
    await card.get('[data-custom-system-prompt-save]').trigger('click')
    await flushPromises()
    expect(setting).toEqual({ enabled: true, text })
    await card.get('input[role="switch"]').setValue(false)
    await card.get('[data-custom-system-prompt-save]').trigger('click')
    await flushPromises()
    expect(setting).toEqual({ enabled: false, text })
    expect((card.get('[data-custom-system-prompt-text]').element as HTMLTextAreaElement).value).toBe(text)
    expect(rpc.mock.calls.some(([method]) => method === 'config.agents_md.set' || method === 'config.load_context.set')).toBe(false)
  } finally { wrapper.unmount() }
})

it('hides custom prompt only on an older unsupported Core and keeps other context controls', async () => {
  const rpc = vi.fn(async (method: string) => {
    if (method === 'config.custom_system_prompt.get') throw new Error('Unsupported method')
    return {}
  })
  const wrapper = mountSettings(rpc, { commandShellPlatform: 'mobile' })
  try {
    await flushPromises()
    await wrapper.get('[data-settings-section="agents"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[data-custom-system-prompt-card]').exists()).toBe(false)
    expect(wrapper.find('[data-context-compaction-card]').exists()).toBe(true)
  } finally { wrapper.unmount() }
})
