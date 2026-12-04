import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import DeviceConsentPanel from './DeviceConsentPanel.vue'
import { deviceConsentUiEnabled, parseSealedConsent } from '../api/deviceConsents'
let wrapper
afterEach(() => { wrapper?.unmount(); wrapper = null })
const response = (ask = 'NOT_GRANTED') => ({ data: { capabilities: Object.fromEntries(
  ['ask', 'asr', 'tts'].map(op => [op, { status: op === 'ask' ? ask : 'NOT_GRANTED', grantAvailable: false, deploymentEligible: false }])
) } })
it('defaults off and rejects unexpected active or deployment-enabled data', () => {
  expect(deviceConsentUiEnabled).toBe(false)
  expect(() => parseSealedConsent(response('ACTIVE').data)).toThrow()
  const data = response().data
  data.capabilities.tts.deploymentEligible = true
  expect(() => parseSealedConsent(data)).toThrow()
})
it('reads only and offers no grant controls', async () => {
  const request = vi.fn().mockResolvedValue(response())
  wrapper = mount(DeviceConsentPanel, { props: { profileId: 13, request } })
  await flushPromises()
  expect(wrapper.text()).toContain('未开放')
  expect(wrapper.findAll('button')).toHaveLength(1)
  expect(request.mock.calls.map(([p,o]) => [p,o.method])).toEqual([['/child-profiles/13/device-consents','GET']])
})
it('requires explicit revoke confirmation, never auto-retries a write', async () => {
  const request = vi.fn().mockResolvedValueOnce(response('REVIEW_REQUIRED')).mockRejectedValueOnce(new Error('lost response'))
  wrapper = mount(DeviceConsentPanel, { props: { profileId: 13, request } })
  await flushPromises()
  await wrapper.findAll('button').find(b => b.text() === '撤回AI 绘本问答许可').trigger('click')
  expect(request).toHaveBeenCalledTimes(1)
  await wrapper.findAll('button').find(b => b.text() === '确认撤回').trigger('click')
  await flushPromises()
  expect(request.mock.calls.map(([,o]) => o.method)).toEqual(['GET','DELETE'])
  expect(wrapper.get('[role=alert]').text()).toContain('不要重复提交')
  expect(wrapper.findAll('button')).toHaveLength(1)
})
it('discards old profile response after switching', async () => {
  let resolve
  const request = vi.fn().mockImplementationOnce(() => new Promise(r => { resolve = r })).mockResolvedValue(response())
  wrapper = mount(DeviceConsentPanel, { props: { profileId: 13, request } })
  await wrapper.setProps({ profileId: 14 })
  await flushPromises()
  resolve(response('REVIEW_REQUIRED'))
  await flushPromises()
  expect(request.mock.calls[0][1].signal.aborted).toBe(true)
  expect(wrapper.text()).not.toContain('记录待核对')
  expect(request.mock.calls[1][0]).toContain('/14/')
})
