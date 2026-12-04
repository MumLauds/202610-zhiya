import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import YayaProfilePermissions from './YayaProfilePermissions.vue'

const agent = { status: 'ACTIVE', deploymentEligible: true, grantedAt: 1, expiresAt: 2,
  noticeVersion: 'yaya-parent-v2', grantedNoticeVersion: 'yaya-parent-v2' }

it.each([
  [{ enabled: false }, '暂未开放'],
  [{ deploymentEligible: false, hasConsent: false }, '当前档案不在试运行范围'],
  [{ deploymentEligible: false, hasConsent: true }, '当前档案不在试运行范围'],
  [{ hasConsent: false, status: 'NOT_GRANTED' }, '尚未授权'],
  [{ status: 'AGENT_CONSENT_REQUIRED' }, '等待授权'],
  [{ status: 'ACTIVE' }, '记忆已开启'],
  [{ status: 'PAUSED' }, '记忆已暂停'],
  [{ status: 'EXPIRED' }, '授权已过期'],
])('shows separate consent states for %j', async (overrides, label) => {
  const request = vi.fn(async path => ({ data: path.endsWith('/yaya-consent') ? agent
    : { enabled: true, deploymentEligible: true, agentConsentReady: true, hasConsent: true, ...overrides } }))
  const wrapper = mount(YayaProfilePermissions, { props: { profileId: 7, request } })
  await flushPromises()
  expect(wrapper.get('.yaya-consent [role="status"]').text()).toContain('已授权')
  const memory = wrapper.get('.profile-memory-status')
  expect(memory.get('[role="status"]').text()).toBe(label)
  expect(memory.findAll('button').map(button => button.text().trim())).toEqual(['管理记忆'])
  await memory.get('button').trigger('click')
  expect(wrapper.emitted('manage-memory')).toHaveLength(1)
  wrapper.unmount()
})

it('clears the previous profile state, discards its late response and retries a read error', async () => {
  let finishPrevious
  let failed = true
  const request = vi.fn(async path => {
    if (path.endsWith('/yaya-consent')) return { data: agent }
    if (path.includes('/7/')) return new Promise(resolve => { finishPrevious = resolve })
    if (failed) throw new Error('temporarily unavailable')
    return { data: { enabled: false } }
  })
  const wrapper = mount(YayaProfilePermissions, { props: { profileId: 7, request } })
  const original = request.mock.calls.find(([path]) => path.endsWith('/memory-settings'))
  await wrapper.setProps({ profileId: 8 })
  finishPrevious({ data: { enabled: true, deploymentEligible: true, status: 'ACTIVE' } })
  await flushPromises()
  expect(original[1].signal.aborted).toBe(true)
  expect(wrapper.get('.profile-memory-status [role="alert"]').text()).toBe('暂时无法读取状态')
  expect(wrapper.get('.profile-memory-status').text()).not.toContain('记忆已开启')
  failed = false
  await wrapper.get('.profile-memory-status button').trigger('click')
  await flushPromises()
  expect(wrapper.get('.profile-memory-status [role="status"]').text()).toBe('暂未开放')
  expect(request).toHaveBeenLastCalledWith('/child-profiles/8/memory-settings', expect.objectContaining({ cache: 'no-store' }))
  wrapper.unmount()
})
