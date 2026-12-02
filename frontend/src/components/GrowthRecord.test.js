import { afterEach, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import GrowthRecord from './GrowthRecord.vue'

const at = '2026-12-01T12:00:00Z'
const book = (storybookId, title, sessionCount) => ({
  storybookId, title, sessionCount, lastReadAt: at,
  finishedCount: 1, readCount: sessionCount, inProgressCount: sessionCount - 1,
})
const recent = book(12, '晚安小熊', 2)
const favorite = book(1, '小狐狸的雨伞', 20)
const row = (readingSessionId, status, mode = 'PARENT_CHILD') =>
  ({ ...favorite, childProfileId: 7, readingSessionId, storyVersionId: 88, status, mode, pageCount: 1 })
const summary = {
  sessions: 50, pages: 72, finished: 4, books: 8, readBooks: 8,
  finishedLast7Days: 4, readingLast30Days: 12, commonStartHour: 20, lastReadAt: at,
  statusCounts: { IN_PROGRESS: 45, FINISHED: 4, INTERRUPTED: 1 }, topBooks: [favorite, recent],
}
let wrapper
afterEach(() => wrapper?.unmount())

const mountHistory = async (books, sessions = [], overview = summary) => {
  const request = async path => ({ data: path.includes('/books?')
    ? { page: 1, hasMore: false, items: books, summary: overview }
    : { page: 1, hasMore: false, items: sessions } })
  wrapper = mount(GrowthRecord, { props: { activeProfileId: 7, request } })
  await flushPromises()
}

it('labels a never-started book timestamp as session activity', async () => {
  await mountHistory([{ ...recent, sessionCount: 1, finishedCount: 0, inProgressCount: 0, readCount: 0 }])
  const group = wrapper.get('[data-storybook-id="12"] .book')
  expect(group.text()).toContain('最近会话活动')
  expect(group.get('time').attributes('datetime')).toBe(at)
  expect(group.text()).not.toContain('最近阅读')
})

it('identifies each historical edition in the expanded book', async () => {
  const editions = [
    { ...row(20, 'FINISHED'), title: favorite.title, versionNumber: 2 },
    { ...row(19, 'INTERRUPTED'), title: '狐狸和旧雨伞', storyVersionId: 87, versionNumber: 1 },
  ]
  await mountHistory([favorite], editions)
  const group = wrapper.get('[data-storybook-id="1"]')
  await group.get('.book').trigger('click')
  await flushPromises()
  const rows = group.findAll('tbody tr')
  expect(rows).toHaveLength(2)
  for (const [i, session] of editions.entries()) {
    expect(rows[i].text()).toContain(session.title)
    expect(rows[i].text()).toContain(`第 ${session.versionNumber} 版`)
    expect(rows[i].text()).toContain(`#${session.readingSessionId}`)
  }
})

it('shows profile topic counts and measured goal days, including zero days meeting the goal', async () => {
  await mountHistory([], [], { ...summary, topics: [{ topic: '自然', sessions: 7 }, { topic: '互助', sessions: 3 }],
    measuredGoalDays: 4, goalDaysMet: 0 })
  const overview = wrapper.get('.growth-overview').text()
  expect(overview).toContain('主题分布（会话次数）')
  expect(overview).toContain('自然 7 次')
  expect(overview).toContain('互助 3 次')
  expect(overview).toContain('4 个有完整起止记录的阅读日中，0 天的会话时长达到当前每日分钟目标')
})

it('keeps overview above independently filtered sessions and jumps to a collapsed book by stable ID', async () => {
  const mainRows = [row(20, 'FINISHED'), row(19, 'IN_PROGRESS'), row(18, 'IN_PROGRESS', 'CHILD_SOLO'), row(17, 'INTERRUPTED')]
  const request = vi.fn(async path => {
    const { pathname, searchParams } = new URL(path, 'http://localhost')
    expect(searchParams.get('childProfileId')).toBe('7')
    const page = Number(searchParams.get('page'))
    if (pathname.endsWith('/books')) return { data: { page, items: [recent], hasMore: true, summary } }
    if (pathname.includes('/books/1/')) return { data: { page, items: [row(page, 'FINISHED')], hasMore: page === 1 } }
    if (searchParams.get('query')) {
      expect(searchParams.get('status')).toBe('FINISHED')
      return { data: { page, items: [], hasMore: false } }
    }
    return { data: { page, items: page === 1 ? mainRows : [row(13, 'FINISHED')], hasMore: page === 1 } }
  })
  wrapper = mount(GrowthRecord, { props: { activeProfileId: 7, request }, attachTo: document.body })
  expect(wrapper.text()).toContain('正在读取成长统计')
  await flushPromises()
  expect(wrapper.findAll('h2').map(heading => heading.text())).toEqual(['阅读亮点', '会话分布', '常读绘本', '阅读足迹', '按绘本分组查看'])
  expect(wrapper.findAll('.stat-card strong').map(metric => metric.text())).toEqual(['50', '4', '8', '72'])
  expect(wrapper.get('.family-bars').text()).toContain('90%')
  expect(wrapper.get('.family-growth-highlight').text()).toContain('20:00 – 22:00')
  const timeline = wrapper.get('.family-growth-history')
  expect(timeline.get('time').text()).toBe('2026-12-01 20:00')
  const rows = timeline.findAll('tbody tr')
  expect(rows.map(tr => tr.findAll('.secondary')[0]?.text() ?? '')).toEqual(['查看小结', '继续阅读', '', ''])
  await rows[0].get('.secondary').trigger('click')
  await rows[1].get('.secondary').trigger('click')
  expect(wrapper.emitted('open').map(([s]) => s.readingSessionId)).toEqual([20, 19])
  expect(wrapper.find('.session-list').exists()).toBe(false)
  await wrapper.get('.growth-rank').trigger('click')
  await flushPromises()
  const group = wrapper.get('[data-storybook-id="1"]')
  expect(document.activeElement).toBe(group.get('.book').element)
  expect(group.get('.book').attributes('aria-expanded')).toBe('true')
  await group.findAll('button').find(button => button.text() === '更多会话').trigger('click')
  await flushPromises()
  expect(group.findAll('tbody tr')).toHaveLength(2)
  await group.get('[aria-label="删除记录 #2"]').trigger('click')
  expect(wrapper.emitted('delete')[0][0].readingSessionId).toBe(2)
  await group.get('.book').trigger('click')
  expect(group.find('tbody').exists()).toBe(false)
  await timeline.findAll('nav button')[1].trigger('click')
  await flushPromises()
  expect(timeline.get('tbody').text()).toContain('#13')
  await timeline.get('.family-sort-time').trigger('click')
  await flushPromises()
  expect(timeline.get('[aria-sort]').attributes('aria-sort')).toBe('ascending')
  expect(request.mock.calls.at(-1)[0]).toContain('order=asc')
  await timeline.get('select').setValue('FINISHED')
  await timeline.get('input').setValue('找不到的书')
  await timeline.get('form').trigger('submit')
  await flushPromises()
  expect(timeline.text()).toContain('暂无匹配的阅读记录')
  expect(wrapper.findAll('.stat-card strong').map(metric => metric.text())).toEqual(['50', '4', '8', '72'])
})

it('keeps a failed overview unknown, retries and clears stale rows when switching profiles', async () => {
  let finishFormerProfile
  const late = new Promise(resolve => { finishFormerProfile = resolve })
  let failed = false
  const request = vi.fn(async path => {
    const formerProfile = path.includes('childProfileId=7')
    if (path.includes('/sessions?')) return formerProfile ? late : { data: { page: 1, items: [], hasMore: false } }
    if (!failed) { failed = true; throw new Error('统计暂不可用') }
    const data = formerProfile ? summary : {
      ...summary, sessions: 0, pages: 0, finished: 0, books: 0, readBooks: 0, lastReadAt: null, statusCounts: {}, topBooks: [],
    }
    return { data: { page: 1, items: [], hasMore: false, summary: data } }
  })
  wrapper = mount(GrowthRecord, { props: { activeProfileId: 7, request } })
  await flushPromises()
  const metrics = () => wrapper.findAll('.stat-card strong').map(metric => metric.text())
  expect(wrapper.get('[role="alert"]').text()).toContain('统计暂不可用')
  expect(metrics()).toEqual(Array(4).fill('—'))
  await wrapper.get('[role="alert"] button').trigger('click')
  await flushPromises()
  expect(metrics()).toEqual(['50', '4', '8', '72'])
  await wrapper.setProps({ activeProfileId: 8 })
  finishFormerProfile({ data: { page: 1, items: [row(20, 'FINISHED')], hasMore: false } })
  await flushPromises()
  expect(metrics()).toEqual(Array(4).fill('0'))
  expect(wrapper.get('.family-bars').text()).not.toContain('NaN')
  expect(wrapper.text()).toContain('继续阅读，积累更多阅读足迹后即可查看。')
  expect(wrapper.text()).toContain('这个档案还没有阅读记录。')
  expect(wrapper.find('tbody').exists()).toBe(false)
})
