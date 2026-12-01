import { afterEach, expect, it, vi } from 'vitest'
import { DOMWrapper, flushPromises, mount } from '@vue/test-utils'
import AccountPage from './AccountPage.vue'
import { recordPlanActivity } from '../data/readingPlan'

const render = (section, overrides = {}) => mount(AccountPage, {
  props: {
    section,
    auth: { nickname: '家长甲', account: 'guardian', authenticated: true },
    totals: {},
    saveProfileAction: vi.fn(),
    ...overrides,
  },
})

afterEach(() => localStorage.clear())

it('keeps a recommended favorite outside the loaded catalogue and restores it on reload', async () => {
  const book = { storyVersionId: 42, source: 'api', title: '松鼠的小船' }
  const auth = { authenticated: true, accountId: 7 }
  const fetch = vi.fn(async () => Response.json({ data: book }))
  vi.stubGlobal('fetch', fetch)
  let wrapper = render('shelf', { auth, recommendations: [{ book }] })
  const openFavorites = () => wrapper.findAll('.family-filter-list button').find(b => b.text() === '收藏').trigger('click')
  try {
    await wrapper.get('.favorite-button').trigger('click')
    await openFavorites()
    expect(wrapper.get('.account-book-identity h3').text()).toBe(book.title)
    expect(fetch).not.toHaveBeenCalled()
    await wrapper.setProps({ books: [book] })
    expect(wrapper.findAll('.account-reading-card')).toHaveLength(1)
    wrapper.unmount()
    wrapper = render('shelf', { auth })
    await openFavorites()
    await flushPromises()
    expect(fetch).toHaveBeenCalledTimes(1)
    expect(wrapper.get('.account-book-identity h3').text()).toBe(book.title)
    await wrapper.get('.favorite-button').trigger('click')
    expect(JSON.parse(localStorage.getItem('zhiya.accountFavorites.7'))).toEqual([])
  } finally {
    wrapper.unmount()
    vi.unstubAllGlobals()
  }
})

it('ignores a previous account’s late detail and lets the new account remove an unavailable favorite', async () => {
  localStorage.setItem('zhiya.accountFavorites.7', '[42]')
  localStorage.setItem('zhiya.accountFavorites.8', '[42]')
  let finish
  vi.stubGlobal('fetch', vi.fn()
    .mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
    .mockResolvedValueOnce(new Response(null, { status: 404 })))
  const wrapper = render('shelf', { auth: { authenticated: true, accountId: 7 } })
  try {
    await wrapper.findAll('.family-filter-list button').find(b => b.text() === '收藏').trigger('click')
    await wrapper.setProps({ auth: { authenticated: true, accountId: 8 } })
    finish(Response.json({ data: { storyVersionId: 42, title: '旧账号的绘本' } }))
    await flushPromises()
    expect(wrapper.get('.account-book-identity h3').text()).toBe('绘本期号 42')
    await wrapper.get('.favorite-button').trigger('click')
    expect(localStorage.getItem('zhiya.accountFavorites.7')).toBe('[42]')
    expect(localStorage.getItem('zhiya.accountFavorites.8')).toBe('[]')
  } finally {
    wrapper.unmount()
    vi.unstubAllGlobals()
  }
})

it('shows the owned profile consent controls and requires an unchecked confirmation', async () => {
  const consent = { status: 'NOT_GRANTED', expiresAt: null, noticeVersion: 'yaya-parent-v2', durationDays: 30, deploymentEligible: true }
  const fetch = vi.fn(async (_, { method }) => Response.json({
    data: method === 'PUT' ? { ...consent, status: 'ACTIVE', grantedAt: Date.now(),
      grantedNoticeVersion: consent.noticeVersion, expiresAt: Date.now() + 86_400_000 } : consent,
  }))
  vi.stubGlobal('fetch', fetch)
  const wrapper = render('children', { profiles: [{ childProfileId: 13, nickname: '合成档案' }] })
  try {
    await flushPromises()
    const panel = wrapper.get('[aria-label="芽芽智能共读授权"]')
    expect(panel.get('[role=status]').text()).toContain('未授权')
    await panel.get('.consent-manage').trigger('click')
    expect(panel.text()).not.toContain('智能回应暂未开通')
    const opener = panel.get('button[aria-haspopup=dialog]')
    await opener.trigger('click')
    const openDialog = () => new DOMWrapper(document.body.querySelector('.consent-dialog'))
    const firstDialog = openDialog()
    expect(firstDialog.text()).toContain('仅适用于芽芽 2.0')
    expect(firstDialog.get('form').element.parentElement.closest('form')).toBeNull()
    expect(firstDialog.get('input[type=checkbox]').element.checked).toBe(false)
    expect(firstDialog.get('button[type=submit]').element.disabled).toBe(true)
    await firstDialog.get('input[type=checkbox]').setValue(true)
    await firstDialog.get('button[type=button]').trigger('click')
    expect(document.body.querySelector('.consent-dialog')).toBeNull()
    expect(fetch.mock.calls.every(([, options]) => options.method === 'GET')).toBe(true)
    await opener.trigger('click')
    const secondDialog = openDialog()
    expect(secondDialog.get('input[type=checkbox]').element.checked).toBe(false)
    await secondDialog.get('input[type=checkbox]').setValue(true)
    await secondDialog.get('form').trigger('submit')
    await flushPromises()
    expect(fetch).toHaveBeenLastCalledWith('/api/v1/child-profiles/13/yaya-consent', expect.objectContaining({
      method: 'PUT', body: JSON.stringify({ confirmed: true, noticeVersion: 'yaya-parent-v2' }),
    }))
    expect(panel.get('[role=status]').text()).toContain('已授权')
    expect(panel.text()).not.toContain('智能回应暂未开通')
    expect(panel.text()).toContain('有效至')
    expect(document.body.querySelector('.consent-dialog')).toBeNull()
    expect(wrapper.find('form.profile-form').exists()).toBe(false)
  } finally {
    wrapper.unmount()
    vi.unstubAllGlobals()
  }
})

it.each(['REVIEW_REQUIRED', 'ACTIVE'])('marks incomplete consent for review and still allows withdrawal (%s)', async status => {
  const expiresAt = Date.now() + 86_400_000
  const consent = { status, expiresAt, noticeVersion: 'yaya-parent-v2', durationDays: 30,
    deploymentEligible: true, grantedAt: null, grantedNoticeVersion: 'yaya-parent-v2' }
  const fetch = vi.fn(async (_, { method }) => Response.json({ data: method === 'DELETE'
    ? { ...consent, status: 'NOT_GRANTED', expiresAt: null } : consent }))
  vi.stubGlobal('fetch', fetch)
  const wrapper = render('children', { profiles: [{ childProfileId: 13, nickname: '合成档案' }] })
  try {
    await flushPromises()
    const panel = wrapper.get('[aria-label="芽芽智能共读授权"]')
    expect(panel.get('[role=status]').text()).toContain('授权记录需要核对，请联系管理员')
    expect(panel.attributes('data-consent-state')).toBe('REVIEW_REQUIRED')
    expect(panel.find('.consent-summary').exists()).toBe(false)
    expect(panel.find('.consent-details').exists()).toBe(false)
    await panel.get('.consent-manage').trigger('click')
    expect(panel.text()).toContain('撤回授权')
    expect(panel.text()).toContain('有效至')
    await panel.get('button[aria-haspopup=dialog]').trigger('click')
    const dialog = new DOMWrapper(document.body.querySelector('.consent-dialog'))
    expect(dialog.find('form').exists()).toBe(false)
    expect(dialog.text()).toContain('授权记录需要核对')
    await dialog.get('button').trigger('click')
    await panel.findAll('button').find(button => button.text() === '撤回授权').trigger('click')
    await flushPromises()
    expect(fetch).toHaveBeenLastCalledWith('/api/v1/child-profiles/13/yaya-consent', expect.objectContaining({
      method: 'DELETE',
    }))
    expect(panel.get('[role=status]').text()).toContain('未授权')
    expect(fetch.mock.calls.map(([, options]) => options.method)).toEqual(['GET', 'DELETE'])
  } finally {
    wrapper.unmount()
    vi.unstubAllGlobals()
  }
})

it.each([
  ['{', ['15', '1', '5']],
  ['null', ['15', '1', '5']],
  ['{"minutes":20,"books":9}', ['20', '1', '5']],
  ['{"minutes":45,"books":3,"weekly":6}', ['45', '3', '6']],
])('loads valid reading plan fields and defaults the rest (%s)', (raw, expected) => {
  localStorage.setItem('zhiya.plan', raw)
  const wrapper = render('plan')
  try {
    expect(wrapper.findAll('.plan-form input').map(({ element }) => element.value)).toEqual(expected)
  } finally {
    wrapper.unmount()
  }
})

it('refreshes the saved plan progress when visible again after midnight', async () => {
  vi.useFakeTimers()
  const evening = new Date(2026, 10, 21, 23, 30)
  vi.setSystemTime(evening)
  recordPlanActivity('8.2', evening.getTime(), 5 * 60_000, 55)
  const wrapper = render('plan', {
    auth: { accountId: 8 }, activeProfileId: 2,
    profiles: [{ childProfileId: 2, preferredMinutes: 15 }],
  })
  const values = () => wrapper.findAll('.stat-card strong').map(item => item.text())
  try {
    expect(values()).toEqual(['5/15', '1/1', '1/5'])
    vi.setSystemTime(new Date(2026, 10, 22, 1))
    document.dispatchEvent(new Event('visibilitychange'))
    await wrapper.vm.$nextTick()
    expect(values()).toEqual(['0/15', '0/1', '1/5'])
  } finally {
    wrapper.unmount()
    vi.useRealTimers()
  }
})

it('offers permanent deletion only for an enrolled guardian', async () => {
  const auth = { role: 'GUARDIAN', authenticated: true, accountId: 7 }
  const wrapper = render('profile', { auth })
  try {
    const opener = () => wrapper.findAll('button').find(button => button.text() === '注销家庭账号')
    expect(opener()).toBeUndefined()
    expect(wrapper.find('input[type=password]').exists()).toBe(false)
    await wrapper.setProps({ auth: { ...auth, accountDeletionAvailable: true } })
    await opener().trigger('click')
    expect(wrapper.get('input[type=password]').exists()).toBe(true)
    await wrapper.setProps({ auth: { ...auth, accountDeletionAvailable: false } })
    expect(wrapper.find('[role=dialog]').exists()).toBe(false)
  } finally {
    wrapper.unmount()
  }
})

it('displays account identity without a nickname form and still emits sign-out', async () => {
  const wrapper = render('profile')
  try {
    expect(wrapper.find('form').exists()).toBe(false)
    const [nickname, account] = wrapper.findAll('.profile-form input')
    expect(nickname.element.value).toBe('家长甲')
    expect(account.element.value).toBe('guardian')
    expect(nickname.element.readOnly && account.element.readOnly).toBe(true)
    await wrapper.get('.profile-form button').trigger('click')
    expect(wrapper.emitted('sign-out')).toHaveLength(1)
  } finally {
    wrapper.unmount()
  }
})

it('shows each child’s authorization state on its own card', async () => {
  vi.stubGlobal('fetch', vi.fn(async path => {
    if (path.includes('/14/')) return Response.json({ error: { message: '暂时不可用' } }, { status: 503 })
    const status = path.includes('/13/') ? 'EXPIRED' : 'ACTIVE'
    return Response.json({ data: { status, noticeVersion: 'yaya-parent-v2', durationDays: 30,
      grantedAt: 1, grantedNoticeVersion: 'yaya-parent-v2', deploymentEligible: true } })
  }))
  const wrapper = render('children', {
    profiles: [12, 13, 14].map(childProfileId => ({ childProfileId })),
  })
  try {
    await flushPromises()
    expect(wrapper.findAll('.consent-state').map(item => item.text())).toEqual(['已授权，可使用芽芽在线回应', '已过期', '暂时无法确认'])
    await wrapper.findAll('.consent-manage')[2].trigger('click')
    expect(wrapper.findAll('.child-card')[2].get('[role=alert]').exists()).toBe(true)
    expect(wrapper.findAll('.child-card')[0].find('[role=alert]').exists()).toBe(false)
  } finally {
    wrapper.unmount()
    vi.unstubAllGlobals()
  }
})

it('sorts dated reading records and keeps the missing-date and summary actions accurate', async () => {
  const recent = new Date(Date.now() - 86_400_000).toISOString()
  const earlier = new Date(Date.now() - 173_000_000).toISOString()
  const base = { storyVersionId: 42, visitedPageNumbers: [1, 2] }
  const wrapper = render('growth', {
    sessions: [
      { ...base, readingSessionId: 3, status: 'IN_PROGRESS', startedAt: recent },
      { ...base, readingSessionId: 2, status: 'FINISHED', startedAt: earlier, endedAt: recent },
      { ...base, readingSessionId: 1, status: 'INTERRUPTED' },
    ],
    books: [{ storyVersionId: 42, source: 'api', title: '小狐狸的雨伞', topics: ['自然'] }],
    totals: { read: 1, pages: 6 },
  })
  const rows = () => wrapper.findAll('tbody tr')
  try {
    expect(wrapper.findAll('.stat-card strong').map(item => item.text())).toEqual(['3', '1', '1', '6'])
    const distribution = wrapper.findAll('.family-bars li').map(row => [
      row.attributes('data-reading-status'), row.get('progress').element.value, row.get('progress').element.max,
    ])
    expect(distribution).toEqual([['CREATED', 0, 3], ['IN_PROGRESS', 1, 3], ['FINISHED', 1, 3], ['INTERRUPTED', 1, 3]])
    expect(wrapper.get('.family-growth-highlight').text()).toContain('近 7 天完成 1 次阅读')
    expect(wrapper.get('.family-ranked-books').text()).toContain('小狐狸的雨伞')
    expect(rows().map(row => row.find('time').exists() ? row.get('time').attributes('datetime') : null))
      .toEqual([recent, earlier, null])
    await wrapper.get('.family-sort-time').trigger('click')
    expect(wrapper.get('th[aria-sort]').attributes('aria-sort')).toBe('ascending')
    expect(rows().map(row => row.find('time').exists() ? row.get('time').attributes('datetime') : null))
      .toEqual([earlier, recent, null])
    await rows()[0].get('button.secondary').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['reader/2']])
    expect(rows()[1].find('button.secondary').exists()).toBe(false)
  } finally {
    wrapper.unmount()
  }
})

it('keeps tied reading highlights stable when the footprint table is sorted', async () => {
  const sessions = [4, 3, 2, 1].map(id => ({
    readingSessionId: id, storyVersionId: id, status: 'IN_PROGRESS', visitedPageNumbers: [1],
    startedAt: new Date(2026, 10, id).toISOString(),
  }))
  const wrapper = render('growth', { sessions })
  try {
    const ranking = () => wrapper.findAll('.family-ranked-books li').map(row => row.text())
    const before = ranking()
    expect(before).toHaveLength(3)
    await wrapper.get('.family-sort-time').trigger('click')
    expect(ranking()).toEqual(before)
  } finally {
    wrapper.unmount()
  }
})

it('uses the all-time completion count if any completion lacks its end time', () => {
  const sessions = [
    { readingSessionId: 1, storyVersionId: 42, status: 'FINISHED', endedAt: new Date().toISOString() },
    { readingSessionId: 2, storyVersionId: 42, status: 'FINISHED' },
  ]
  const wrapper = render('growth', { sessions })
  try {
    const highlights = wrapper.get('.family-growth-highlight').text()
    expect(highlights).toContain('已完成 2 次阅读')
    expect(highlights).not.toContain('近 7 天')
  } finally {
    wrapper.unmount()
  }
})

it('updates the seven-day completion count across local midnight', async () => {
  vi.useFakeTimers()
  vi.setSystemTime(new Date(2026, 10, 27, 23, 59, 59))
  const sessions = [{ readingSessionId: 1, storyVersionId: 42, status: 'FINISHED',
    endedAt: new Date(2026, 10, 21, 12).toISOString() }]
  const wrapper = render('growth', { sessions })
  try {
    expect(wrapper.get('.family-growth-highlight').text()).toContain('近 7 天完成 1 次阅读')
    await vi.advanceTimersByTimeAsync(1000)
    expect(wrapper.get('.family-growth-highlight').text()).toContain('近 7 天完成 0 次阅读')
  } finally {
    wrapper.unmount()
    vi.useRealTimers()
  }
})

it('saves local topics and distinguishes saved plans from restored defaults', async () => {
  const wrapper = render('plan', {
    auth: { accountId: 8 }, activeProfileId: 2,
    profiles: [{ childProfileId: 2, preferredMinutes: 12 }],
  })
  try {
    const fields = () => wrapper.findAll('.plan-form input').map(({ element }) => element.value)
    await wrapper.get('.plan-form input').setValue('25')
    await wrapper.get('.plan-form textarea').setValue('动物、森林')
    await wrapper.get('.plan-form').trigger('submit')
    expect(JSON.parse(localStorage.getItem('zhiya.plan.8.2'))).toMatchObject({ minutes: 25, topics: '动物、森林' })
    await wrapper.get('.family-plan-footer button.secondary').trigger('click')
    expect(fields()).toEqual(['12', '1', '5'])
    expect(JSON.parse(localStorage.getItem('zhiya.plan.8.2')).minutes).toBe(25)
  } finally {
    wrapper.unmount()
  }
})
