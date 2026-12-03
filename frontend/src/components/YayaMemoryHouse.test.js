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
