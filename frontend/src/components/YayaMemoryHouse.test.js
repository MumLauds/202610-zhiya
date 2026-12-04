import { flushPromises, mount } from '@vue/test-utils'
import { h } from 'vue'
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
    expect(wrapper.get('.memory-status').text()).toBe('暂未开放')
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

it('separates a service error from intentional closure and supports retry', async () => {
  const request = vi.fn()
    .mockRejectedValueOnce(new Error('connection unavailable'))
    .mockResolvedValueOnce({ data: { enabled: false, deploymentEligible: true, agentConsentReady: true,
      hasConsent: false, status: 'NOT_GRANTED' } })
  const wrapper = mount(YayaMemoryHouse, { props: { profileId: 7, nickname: '小禾', request } })
  try {
    await flushPromises()
    expect(wrapper.get('.memory-status').text()).toBe('暂时无法读取设置')
    expect(wrapper.get('[role="alert"]').text()).toContain('重新读取')
    expect(wrapper.text()).not.toContain('暂未开放')
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.get('h2').text()).toBe('小禾的共读记忆')
    expect(wrapper.get('.memory-status').text()).toBe('暂未开放')
    expect(wrapper.text()).toContain('这个档案已完成智能共读授权')
    expect(wrapper.text()).toContain('正常绘本阅读和智能共读不受影响')
    expect(wrapper.find('button').exists()).toBe(false)
    expect(wrapper.find('.memory-card').exists()).toBe(false)
  } finally {
    wrapper.unmount()
  }
})

it.each([false, true])('hides enrollment when the profile is ineligible (hasConsent=%s)', async (hasConsent) => {
  const request = vi.fn(async (path, options) => {
    if (path.includes('/memories?')) {
      return { data: { items: [{
        memoryId: 3, revision: 1, type: 'INTEREST', value: '喜欢观察萤火虫', status: 'ACTIVE',
        updatedAt: 0, sources: [], evidenceCount: 0,
      }], page: 1, hasMore: false } }
    }
    return { data: {
      enabled: true, deploymentEligible: false, hasConsent: options.method === 'DELETE' ? false : hasConsent,
      agentConsentReady: false, status: hasConsent ? 'AGENT_CONSENT_REQUIRED' : 'NOT_GRANTED',
    } }
  })
  const wrapper = mount(YayaMemoryHouse, { props: { profileId: 7, request }, global: { stubs: { teleport: true } } })
  try {
    await flushPromises()
    expect(wrapper.get('.memory-status').text()).toBe('当前档案未参与试运行')
    expect(wrapper.text()).toContain('正常共读不受影响')
    expect(wrapper.text()).toContain(hasConsent ? '记忆暂不用于后续共读' : '暂不能开启长期记忆')
    expect(wrapper.text()).not.toMatch(/开启，由你决定|让芽芽记住孩子|重新确认长期记忆授权/)
    expect(wrapper.findAll('button').map(button => button.text())).toEqual(
      hasConsent ? ['撤销并删除全部', '修改或审核', '删除'] : [],
    )
    expect(request.mock.calls.map(([path]) => path)).toEqual(
      hasConsent ? ['/child-profiles/7/memory-settings', '/child-profiles/7/memories?page=1']
        : ['/child-profiles/7/memory-settings'],
    )
    if (hasConsent) {
      expect(wrapper.text()).toContain('喜欢观察萤火虫')
      await wrapper.get('.memory-intro button').trigger('click')
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      expect(request).toHaveBeenLastCalledWith('/child-profiles/7/memory-consent',
        expect.objectContaining({ method: 'DELETE' }))
      expect(wrapper.text()).not.toContain('喜欢观察萤火虫')
    }
  } finally {
    wrapper.unmount()
  }
})

it('aborts the previous profile request and never displays its late results after a profile switch', async () => {
  let resolvePreviousCards
  const request = vi.fn(async path => {
    if (path === '/child-profiles/7/memories?page=1') {
      return new Promise(resolve => { resolvePreviousCards = resolve })
    }
    const isPrevious = path === '/child-profiles/7/memory-settings'
    return { data: { enabled: true, deploymentEligible: isPrevious, agentConsentReady: isPrevious,
      hasConsent: isPrevious, status: isPrevious ? 'ACTIVE' : 'NOT_GRANTED' } }
  })
  const wrapper = mount({
    props: { profileId: Number },
    setup: props => () => h(YayaMemoryHouse, { key: props.profileId, profileId: props.profileId, request }),
  }, { props: { profileId: 7 }, global: { stubs: { teleport: true } } })
  try {
    await flushPromises()
    const previousSignal = request.mock.calls[1][1].signal
    await wrapper.setProps({ profileId: 8 })
    resolvePreviousCards({ data: { items: [{ memoryId: 44, value: '上一档案的私有记忆' }], page: 1, hasMore: false } })
    await flushPromises()
    expect(previousSignal.aborted).toBe(true)
    expect(wrapper.get('.memory-status').text()).toBe('当前档案未参与试运行')
    expect(wrapper.text()).not.toContain('上一档案的私有记忆')
    expect(wrapper.findAll('button')).toHaveLength(0)
    expect(request.mock.calls.map(([path]) => path)).toEqual([
      '/child-profiles/7/memory-settings', '/child-profiles/7/memories?page=1', '/child-profiles/8/memory-settings',
    ])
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
