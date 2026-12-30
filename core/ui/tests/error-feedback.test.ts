import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import ErrorFeedback from '../src/components/ErrorFeedback.vue'
import ErrorFeedbackDialog from '../src/components/ErrorFeedbackDialog.vue'
import CoreToastHost from '../src/components/CoreToastHost.vue'
import RemoteConnectionProgress from '../src/components/RemoteConnectionProgress.vue'
import { defineComponent, h, provide, ref } from 'vue'
import { useCoreToast, showToast } from '../src/composables/useCoreToast'
import { buildErrorFeedback, feedbackUrl, errorFeedbackKey } from '../src/helpers/errorFeedback'
import { copyText } from '../src/helpers/clipboard'
import { openExternalUrl } from '../src/helpers/openUrl'

vi.mock('../src/helpers/clipboard', () => ({ copyText: vi.fn(async () => {}) }))
vi.mock('../src/helpers/openUrl', () => ({ openExternalUrl: vi.fn(async () => true) }))
beforeEach(() => vi.clearAllMocks())
afterEach(() => { document.body.innerHTML = ''; delete window.__LAMTOOLS_APP_VERSION__ })

describe('error feedback', () => {
  it('only prepares explicit diagnostic fields and removes common secrets', () => {
    const result = buildErrorFeedback({ area:'Realtime', version:'0.4.10', platform:'Windows',
      error:'connection failed: Authorization: Bearer abc123 https://private.local?q=secret api_key=sk-test user@example.com' }, new Date('2026-12-25T06:00:00Z'))
    expect(result).toContain('connection failed')
    expect(result).toContain('Version: 0.4.10')
    expect(result).toContain('2026-12-25T06:00:00.000Z')
    for (const secret of ['abc123', 'private.local', 'sk-test', 'user@example.com']) expect(result).not.toContain(secret)
  })

  it('redacts JSON-encoded credentials and standalone Sunday keys in the actual feedback draft', async () => {
    const sundayKey = 'sun_' + 'A'.repeat(43)
    const error = JSON.stringify({
      api_key: 'fixture-api-value',
      access_token: 'fixture-access-value',
      refresh_token: 'fixture-refresh-value',
      password: 'fixture-password-value" tail',
      detail: 'HTTP 401: upstream rejected ' + sundayKey,
    })
    const wrapper = mount(ErrorFeedback, { props:{ area:'Models / Configuration', error }, attachTo: document.body })
    try {
      await wrapper.get('.error-feedback-trigger').trigger('click')
      await flushPromises()
      const draft = document.querySelector<HTMLTextAreaElement>('dialog[open] textarea')!.value
      for (const secret of ['fixture-api-value', 'fixture-access-value', 'fixture-refresh-value', 'fixture-password-value', ' tail', sundayKey]) {
        expect(draft).not.toContain(secret)
      }
      expect(draft).toContain('HTTP 401: upstream rejected')
      expect(draft).toContain('Models / Configuration')
      expect(copyText).not.toHaveBeenCalled()
      expect(openExternalUrl).not.toHaveBeenCalled()
    } finally { wrapper.unmount() }
  })

  it('creates no draft or transmission until the user opens feedback and deliberately copies it', async () => {
    window.__LAMTOOLS_APP_VERSION__ = '0.4.10'
    const wrapper = mount(ErrorFeedback, { props:{ area:'Realtime', error:'Core returned HTTP 503' }, attachTo: document.body })
    try {
      expect(document.querySelector('dialog[open]')).toBeNull()
      await wrapper.get('.error-feedback-trigger').trigger('click')
      await flushPromises()
      const draft = document.querySelector('textarea')!
      expect(draft.value).toContain('Core returned HTTP 503')
      expect(draft.value).toContain('0.4.10')
      expect(copyText).not.toHaveBeenCalled()
      expect(openExternalUrl).not.toHaveBeenCalled()
      draft.value += 'Additional detail'
      draft.dispatchEvent(new Event('input'))
      await flushPromises()
      document.querySelector<HTMLButtonElement>('[data-feedback-open]')!.click()
      await flushPromises()
      expect(copyText).toHaveBeenCalledWith(expect.stringContaining('Additional detail'), expect.any(Function), expect.any(HTMLElement))
      expect(openExternalUrl).toHaveBeenCalledExactlyOnceWith(feedbackUrl)
      expect(document.querySelector('.error-feedback-notice')?.textContent).toContain('粘贴并提交')
    } finally { wrapper.unmount() }
  })

  it('keeps an editable draft after clipboard failure and does not claim to open a feedback page', async () => {
    vi.mocked(copyText).mockRejectedValueOnce(new Error('permission denied'))
    const wrapper = mount(ErrorFeedback, { props:{ area:'Agent', error:'model unavailable' }, attachTo: document.body })
    try {
      await wrapper.get('.error-feedback-trigger').trigger('click')
      await flushPromises()
      document.querySelector<HTMLButtonElement>('[data-feedback-open]')!.click()
      await flushPromises()
      expect(openExternalUrl).not.toHaveBeenCalled()
      expect(document.querySelector('.error-feedback-notice')?.textContent).toContain('复制失败')
      expect(document.querySelector('textarea')?.value).toContain('model unavailable')
    } finally { wrapper.unmount() }
  })

  it('does not render an entry for empty errors', () => {
    const wrapper = mount(ErrorFeedback, { props:{ area:'Agent', error:'' } })
    expect(wrapper.find('.error-feedback-trigger').exists()).toBe(false)
    wrapper.unmount()
  })
})

it('keeps an opened report when a temporary toast disappears', async () => {
  const shell = defineComponent({
    setup() {
      const draft = ref<string | null>(null)
      provide(errorFeedbackKey, text => { draft.value = text })
      return () => [h(CoreToastHost), h(ErrorFeedbackDialog,{report:draft.value,onClose:()=>draft.value=null})]
    }
  })
  const wrapper = mount(shell, { attachTo: document.body })
  try {
    const id = showToast('error', 'Transient service error')
    await flushPromises()
    await wrapper.get('.error-feedback-trigger').trigger('click')
    await flushPromises()
    useCoreToast().dismiss(id)
    await flushPromises()
    expect(wrapper.find('.error-feedback-trigger').exists()).toBe(false)
    expect(document.querySelector<HTMLTextAreaElement>('dialog[open] textarea')?.value).toContain('Transient service error')
  } finally { useCoreToast().dismissAll(); wrapper.unmount() }
})

it('offers feedback for a failed remote connection but not while starting', async () => {
  const wrapper = mount(RemoteConnectionProgress, { props:{title:'Connecting',detail:'Service unavailable',failed:true,retry:true} })
  try {
    expect(wrapper.find('.error-feedback-trigger').exists()).toBe(true)
    await wrapper.setProps({failed:false})
    expect(wrapper.find('.error-feedback-trigger').exists()).toBe(false)
  } finally { wrapper.unmount() }
})
it('automatically includes the current redacted worker diagnostics in the editable issue draft', async () => {
  const wrapper = mount(ErrorFeedback, {props: {area:'Local models / Deployment', error:'Startup failed',
    diagnostics:'Stage: load\nProcess exit code: 17\nstderr: CUDA failed\napi_key="fixture-secret-value"'}, attachTo: document.body})
  try {
    await wrapper.get('.error-feedback-trigger').trigger('click')
    await flushPromises()
    const draft = document.querySelector<HTMLTextAreaElement>('dialog[open] textarea')!.value
    expect(draft).toContain('Diagnostic log (redacted):')
    expect(draft).toContain('Process exit code: 17')
    expect(draft).toContain('CUDA failed')
    expect(draft).not.toContain('fixture-secret-value')
    expect(copyText).not.toHaveBeenCalled()
    expect(openExternalUrl).not.toHaveBeenCalled()
  } finally { wrapper.unmount() }
})


it('redacts credential headers and Linux home paths in the actual diagnostic feedback draft', async () => {
  const wrapper = mount(ErrorFeedback, { props: { area: 'Network / Provider', error: 'HTTP 401: authorization failed',
    diagnostics: [
      'Authorization: Basic Zml4dHVyZS1jcmVkZW50aWFs',
      'Cookie: session=fixture-session-value; other=fixture-cookie-value',
      'Set-Cookie: session=fixture-set-cookie; Secure; HttpOnly',
      JSON.stringify({ client_secret: 'fixture-client-secret', authorization: 'Basic fixture-basic-json', cookie: 'fixture-json-cookie', x_api_key: 'fixture-x-api-key' }),
      'File "/home/fixture-person/work/private.py", line 42',
      'Proxy-Authorization: Digest username=fixture-digest-user, response=fixture-digest-value',
      'request header Cookie: session=fixture-inline-cookie; other=fixture-inline-other',
      'Cookie:',
      'Authorization=Basic fixture-basic-equals',
      'api_key=',
      'stderr: GPU backend unavailable',
      'Basic model loading failed',
    ].join('\n') }, attachTo: document.body })
  try {
    await wrapper.get('.error-feedback-trigger').trigger('click')
    await flushPromises()
    const draft = document.querySelector<HTMLTextAreaElement>('dialog[open] textarea')!.value
    for (const secret of ['Zml4dHVyZS1jcmVkZW50aWFs', 'fixture-session-value', 'fixture-cookie-value', 'fixture-set-cookie', 'fixture-client-secret', 'fixture-basic-json', 'fixture-json-cookie', 'fixture-x-api-key', 'fixture-person', 'private.py', 'fixture-digest-user', 'fixture-digest-value', 'fixture-inline-cookie', 'fixture-inline-other', 'fixture-basic-equals']) {
      expect(draft, 'leaked ' + secret).not.toContain(secret)
    }
    expect(draft).toContain('HTTP 401: authorization failed')
    expect(draft).toContain('line 42')
    expect(draft).toContain('GPU backend unavailable')
    expect(draft).toContain('Basic model loading failed')
    expect(copyText).not.toHaveBeenCalled()
    expect(openExternalUrl).not.toHaveBeenCalled()
  } finally { wrapper.unmount() }
})
