import { afterEach, expect, it, vi } from 'vitest'
import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import YayaConsentPanel from './YayaConsentPanel.vue'

let wrapper
afterEach(() => wrapper?.unmount())

const consent = { status: 'NOT_GRANTED', noticeVersion: 'yaya-parent-v2', durationDays: 30, deploymentEligible: true }
const dialog = () => new DOMWrapper(document.body.querySelector('[role=dialog]'))

it.each(['GET', 'PUT', 'DELETE'])('keeps a read-only notice and restores focus after a failed %s', async method => {
  const initial = { ...consent, status: method === 'DELETE' ? 'ACTIVE' : 'NOT_GRANTED' }
  const request = vi.fn(async (_, options) => {
    if (options.method === method) throw new Error('授权服务暂不可用')
    return { data: initial }
  })
  wrapper = mount(YayaConsentPanel, { attachTo: document.body, props: { profileId: 13, request } })
  await flushPromises()
  const opener = wrapper.get('[aria-haspopup=dialog]')
  if (method === 'PUT') {
    await opener.trigger('click')
    await dialog().get('input').setValue(true)
    await dialog().get('form').trigger('submit')
  } else if (method === 'DELETE') {
    await wrapper.findAll('button').find(button => button.text() === '撤回授权').trigger('click')
  }
  await flushPromises()
  expect(wrapper.get('[role=alert]').text()).toContain('授权服务暂不可用')
  expect(opener.element.isConnected).toBe(true)
  if (method === 'PUT') expect(document.activeElement).toBe(opener.element)

  const calls = request.mock.calls.length
  await opener.trigger('click')
  expect(document.activeElement).toBe(dialog().get('h2').element)
  expect(dialog().text()).toContain('仅适用于芽芽 2.0')
  expect(dialog().find('form').exists()).toBe(false)
  expect(dialog().find('input').exists()).toBe(false)
  await dialog().get('button').trigger('click')
  expect(document.querySelector('[role=dialog]')).toBeNull()
  expect(document.activeElement).toBe(opener.element)
  expect(request).toHaveBeenCalledTimes(calls)
})
