import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import ReadingHistoryGroups from './ReadingHistoryGroups.vue'

const book = { storybookId: 3, storyVersionId: 30, versionNumber: 2, title: '树下的小屋',
  sessionCount: 53, pageCount: 68, lastReadAt: '2026-11-01T04:00:00Z' }
const session = { ...book, readingSessionId: 65, status: 'FINISHED', mode: 'PARENT_CHILD', summary: '看到小屋。' }
const result = (items, page, hasMore = false) => ({ data: { items, page, hasMore } })

it('expands paginated editions, preserves session links and discards an old profile response', async () => {
  let late
  const request = vi.fn(async (url, { signal }) => {
    const path = new URL(url, 'https://fixture.invalid')
    if (path.searchParams.get('childProfileId') === '2') return result([], 1)
    if (path.pathname.endsWith('/sessions') && path.searchParams.get('page') === '2') {
      return new Promise(resolve => { late = { resolve, signal } })
    }
    if (path.pathname.endsWith('/sessions')) return result([session], 1, true)
    return { data: { ...result([book], 1).data, summary: { sessions: 53, books: 1, finished: 20, pages: 68,
      reports: 20, topics: [{ topic: '自然', sessions: 53 }], measuredGoalDays: 3, goalDaysMet: 2 } } }
  })
  const wrapper = mount(ReadingHistoryGroups, { props: { request, activeProfileId: 1, profiles: [
    { childProfileId: 1 }, { childProfileId: 2 },
  ] } })
  await flushPromises()
  expect(wrapper.text()).toContain('53 次会话')
  await wrapper.get('.book').trigger('click')
  await flushPromises()
  await wrapper.get('.session-list section button').trigger('click')
  expect(wrapper.emitted('open')).toEqual([[session]])
  await wrapper.findAll('button').find(b => b.text() === '更多会话').trigger('click')
  await wrapper.setProps({ activeProfileId: 2 })
  expect(late.signal.aborted).toBe(true)
  late.resolve(result([{ ...session, summary: '旧档案迟到的记录' }], 2))
  await flushPromises()
  expect(wrapper.text()).toContain('当前条件下还没有阅读记录')
  expect(wrapper.text()).not.toContain('旧档案')
  await wrapper.findAll('select')[1].setValue('INTERRUPTED')
  expect(request.mock.calls.at(-1)[0]).toContain('status=INTERRUPTED')
  wrapper.unmount()
})
