import { afterEach, expect, it, vi } from 'vitest'
import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import YayaConsentPanel from './YayaConsentPanel.vue'

let wrapper
afterEach(() => wrapper?.unmount())

const consent = { status: 'NOT_GRANTED', noticeVersion: 'yaya-parent-v2', durationDays: 30, deploymentEligible: true }
const dialog = () => new DOMWrapper(document.body.querySelector('[role=dialog]'))

it.each(['GET', 'PUT', 'DELETE'])('keeps a read-only notice and restores focus after a failed %s', async method => {
  const initial = method === 'DELETE'
    ? { ...consent, status: 'ACTIVE', grantedAt: 1, grantedNoticeVersion: consent.noticeVersion }
    : consent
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

it.each([true, false])('keeps valid consent separate from deployment in compact mode (%s)', async eligible => {
  const grant = { ...consent, status: 'ACTIVE', grantedAt: 1, grantedNoticeVersion: consent.noticeVersion,
    deploymentEligible: eligible }
  const request = vi.fn(async () => ({ data: grant }))
  wrapper = mount(YayaConsentPanel, { attachTo: document.body, props: { profileId: 13, request, compact: true } })
  await flushPromises()
  expect(wrapper.get('[role=status]').text()).toContain(eligible ? '已授权，可使用芽芽在线回应'
    : '授权已完成，当前账号暂未开通在线回应')
  expect(wrapper.find('.consent-details').exists()).toBe(false)
})

it('refreshes a failed lookup and lets a guardian explicitly reconfirm a legacy grant', async () => {
  const request = vi.fn().mockRejectedValueOnce(new Error('暂时无法读取')).mockResolvedValue({
    data: { ...consent, status: 'REVIEW_REQUIRED', expiresAt: Date.now() + 86400000 },
  })
  wrapper = mount(YayaConsentPanel, { attachTo: document.body, props: { profileId: 13, request, compact: true } })
  await flushPromises()
  expect(wrapper.get('[role=alert]').text()).toContain('暂时无法读取')
  await wrapper.get('.consent-manage').trigger('click')
  await wrapper.get('.consent-refresh').trigger('click')
  await flushPromises()
  expect(wrapper.get('[role=status]').text()).toContain('请阅读当前说明，重新确认智能共读授权')
  expect(wrapper.find('[role=alert]').exists()).toBe(false)
  await wrapper.get('[aria-haspopup=dialog]').trigger('click')
  expect(dialog().get('input').element.checked).toBe(false)
  expect(request.mock.calls.map(([, options]) => options.method)).toEqual(['GET', 'GET'])
  await dialog().get('input').setValue(true)
  await dialog().get('form').trigger('submit')
  expect(request).toHaveBeenLastCalledWith('/child-profiles/13/yaya-consent', expect.objectContaining({
    method: 'PUT', body: { confirmed: true, noticeVersion: 'yaya-parent-v2' },
  }))
})
