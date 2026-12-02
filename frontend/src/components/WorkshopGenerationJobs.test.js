import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import WorkshopGenerationJobs from './WorkshopGenerationJobs.vue'
import { listGenerationJobs } from '../api/storyWorkshop'

vi.mock('../api/storyWorkshop', async importOriginal => ({
  ...await importOriginal(), listGenerationJobs: vi.fn(),
}))

it('keeps history closed and preserves the newest summary while browsing older pages', async () => {
  const job = { jobId: 23, status: 'SUCCEEDED', phase: 'DONE', pages: [{ pageNumber: 1, status: 'FAILED', retryable: true }] }
  listGenerationJobs.mockResolvedValueOnce({ items: [job], total: 13, hasMore: true })
    .mockResolvedValueOnce({ items: [{ ...job, jobId: 1 }], total: 13, hasMore: false })
  const wrapper = mount(WorkshopGenerationJobs, { props: { accountId: 3 } })
  await flushPromises()
  const toggle = wrapper.get('button[aria-expanded]')
  expect(toggle.attributes('aria-expanded')).toBe('false')
  expect(toggle.text()).toContain('共 13 条')
  expect(wrapper.find('details').exists()).toBe(false)
  await toggle.trigger('click')
  expect(wrapper.findAll('details').every(row => !row.element.open)).toBe(true)
  await wrapper.findAll('button').find(b => b.text() === '下一页').trigger('click')
  await flushPromises()
  expect(toggle.text()).toContain('#23')
  expect(wrapper.get('details summary').text()).toContain('#1')
  wrapper.unmount()
})

it('shows the failure reason and clears the previous family summary when the account changes', async () => {
  const failed = { jobId: 19, status: 'FAILED', phase: 'DONE', errorCode: 'TEXT_MODEL_TIMEOUT', errorMessage: '文字生成超时' }
  listGenerationJobs.mockResolvedValueOnce({ items: [failed], total: 1, hasMore: false })
    .mockResolvedValueOnce({ items: [], total: 0, hasMore: false })
  const wrapper = mount(WorkshopGenerationJobs, { props: { accountId: 3 } })
  await flushPromises()
  await wrapper.get('.history-toggle').trigger('click')
  expect(wrapper.get('.job-row summary').text()).toContain('文字生成超时')
  expect(wrapper.find('.job-row button').exists()).toBe(false)
  await wrapper.setProps({ accountId: 4 })
  await flushPromises()
  expect(wrapper.get('.history-toggle').attributes('aria-expanded')).toBe('false')
  expect(wrapper.text()).toContain('共 0 条')
  expect(wrapper.text()).not.toContain('#19')
  wrapper.unmount()
})
