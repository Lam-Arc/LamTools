
import { mount, flushPromises } from '@vue/test-utils'
import { expect, it } from 'vitest'
import RemoteConnectionProgress from '../src/components/RemoteConnectionProgress.vue'

it('keeps keyboard focus in the connection card when retry changes it to busy', async () => {
  const wrapper = mount(RemoteConnectionProgress, {
    attachTo: document.body,
    props: { title: 'Cannot connect', failed: true, retry: true },
  })
  try {
    const retry = wrapper.get('.remote-connection-progress__retry')
    const cancel = wrapper.get('[data-remote-connection-cancel]')
    ;(retry.element as HTMLButtonElement).focus()
    expect(document.activeElement).toBe(retry.element)
    await retry.trigger('click')
    expect(wrapper.emitted('retry')).toEqual([[]])

    await wrapper.setProps({ title: 'Connecting', failed: false })
    await flushPromises()
    expect(wrapper.find('.remote-connection-progress__retry').exists()).toBe(false)
    expect(document.activeElement).toBe(cancel.element)
  } finally {
    wrapper.unmount()
  }
})

it('does not take focus from another control while status changes', async () => {
  const outside = document.createElement('button')
  document.body.append(outside)
  const wrapper = mount(RemoteConnectionProgress, {
    attachTo: document.body,
    props: { title: 'Cannot connect', failed: true, retry: true },
  })
  try {
    outside.focus()
    await wrapper.setProps({ title: 'Connecting', failed: false })
    await flushPromises()
    expect(document.activeElement).toBe(outside)
  } finally {
    wrapper.unmount()
    outside.remove()
  }
})

it('keeps a still-visible retry button focused after another failure', async () => {
  const wrapper = mount(RemoteConnectionProgress, {
    attachTo: document.body,
    props: { title: 'Cannot connect', failed: true, retry: true },
  })
  try {
    const retry = wrapper.get('.remote-connection-progress__retry')
    ;(retry.element as HTMLButtonElement).focus()
    await wrapper.setProps({ detail: 'No reply from the computer' })
    await flushPromises()
    expect(document.activeElement).toBe(retry.element)
  } finally {
    wrapper.unmount()
  }
})
