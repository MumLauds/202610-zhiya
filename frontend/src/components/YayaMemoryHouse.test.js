import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import YayaMemoryHouse from './YayaMemoryHouse.vue'

it('lets a guardian revoke existing consent while memory is disabled', async () => {
  const request = vi.fn()
    .mockResolvedValueOnce({ data: { enabled: false, hasConsent: true, status: 'ACTIVE' } })
    .mockResolvedValueOnce({ data: { enabled: false, hasConsent: false, status: 'NOT_GRANTED' } })
  const wrapper = mount(YayaMemoryHouse, {
    props: { profileId: 7, request },
    global: { stubs: { teleport: true } },
  })
  try {
    await flushPromises()
    expect(wrapper.findAll('button').map(button => button.text())).toEqual(['撤销并删除全部'])
    await wrapper.get('button').trigger('click')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(request).toHaveBeenCalledTimes(2)
    expect(request).toHaveBeenLastCalledWith('/child-profiles/7/memory-consent',
      expect.objectContaining({ method: 'DELETE' }))
    expect(wrapper.find('button').exists()).toBe(false)
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  } finally {
    wrapper.unmount()
  }
})


it('keeps the two permissions separate and requires a fresh checkbox for each', async () => {
  let inputReady = false
  let memoryReady = false
  const settings = () => ({ enabled: true, deploymentEligible: true, agentConsentReady: inputReady,
    hasConsent: memoryReady, status: memoryReady ? 'ACTIVE' : 'NOT_GRANTED',
    durationDays: 90, noticeVersion: 'yaya-memory-v1' })
  const request = vi.fn(async (path, options) => {
    if (path.endsWith('/yaya-consent')) {
      if (options.method === 'PUT') inputReady = true
      return { data: { status: inputReady ? 'ACTIVE' : 'NOT_GRANTED', noticeVersion: 'yaya-parent-v2', durationDays: 30 } }
    }
    if (path.endsWith('/memory-consent') && options.method === 'PUT') memoryReady = true
    if (path.includes('/memories?')) return { data: { items: [], page: 1, hasMore: false } }
    return { data: settings() }
  })
  const wrapper = mount(YayaMemoryHouse, { props: { profileId: 7, request }, global: { stubs: { teleport: true } } })
  try {
    await flushPromises()
    expect(wrapper.text()).toContain('让芽芽记住孩子的阅读小发现')
    expect(wrapper.text()).not.toContain('查看授权说明并开启')
    for (const label of ['了解并授权', '查看授权说明并开启']) {
      await wrapper.findAll('button').find(button => button.text() === label).trigger('click')
      const dialog = wrapper.get('[role=dialog]')
      expect(dialog.get('input').element.checked).toBe(false)
      expect(dialog.get('[type=submit]').element.disabled).toBe(true)
      expect(memoryReady).toBe(false)
      await dialog.get('input').setValue(true)
      await wrapper.get('form').trigger('submit')
      await flushPromises()
    }
    expect(request.mock.calls.filter(([, options]) => options.method === 'PUT').map(([path]) => path))
      .toEqual(['/child-profiles/7/yaya-consent', '/child-profiles/7/memory-consent'])
    expect(wrapper.text()).toContain('记忆已开启')
  } finally {
    wrapper.unmount()
  }
})
