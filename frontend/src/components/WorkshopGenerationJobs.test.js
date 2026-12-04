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

it('shows that an incomplete role needs a new draft in both collapsed and expanded history', async () => {
  const job = { jobId: 24, status: 'SUCCEEDED', phase: 'DONE',
    pages: [{ pageNumber: 5, status: 'FAILED', reason: 'MISSING_STORY_ROLE', retryable: false }] }
  listGenerationJobs.mockResolvedValueOnce({ items: [job], total: 1, hasMore: false })
  const wrapper = mount(WorkshopGenerationJobs, { props: { accountId: 3 } })
  await flushPromises()
  expect(wrapper.get('.history-toggle').text()).toContain('需要重新生成草稿')
  await wrapper.get('.history-toggle').trigger('click')
  expect(wrapper.get('.page-detail').text()).toContain('重新生成草稿')
  expect(wrapper.find('.page-detail button').exists()).toBe(false)
  wrapper.unmount()
})

it('shows submission and completion times for each task as they become available', async () => {
  const submitted = Date.parse('2026-12-02T04:15:00Z')
  const completed = Date.parse('2026-12-02T04:28:00Z')
  listGenerationJobs.mockResolvedValueOnce({ items: [
    { jobId: 2, status: 'RUNNING', phase: 'TEXT', startedAt: completed, completedAt: null },
    { jobId: 1, status: 'SUCCEEDED', phase: 'DONE', startedAt: submitted, completedAt: completed },
  ], total: 2, hasMore: false })
  const wrapper = mount(WorkshopGenerationJobs, { props: { accountId: 3 } })
  await flushPromises()
  await wrapper.get('.history-toggle').trigger('click')
  const [running, finished] = wrapper.findAll('.job-row')
  expect(running.text()).toContain('提交于 2026-12-02 12:28')
  expect(running.text()).not.toContain('结束于')
  expect(finished.text()).toContain('提交于 2026-12-02 12:15')
  expect(finished.text()).toContain('结束于 2026-12-02 12:28')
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
