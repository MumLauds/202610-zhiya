import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'
import { growthHistoryResponse } from '../tests/growthHistoryFixture'
import { mountApp } from '../tests/mountApp'
import { ApiError } from './api/client'
import { currentIdentity, login, parentUnlock } from './api/auth'
import { deleteProfile, listProfiles } from './api/profiles'
import { getStoryVersion, listStorybooks, recommendStorybooks } from './api/storybooks'
import { addReadingEvent, createReadingSession, deleteReadingSession, getDeletionStatus, getReadingSession, listReadingSessions, updateReadingMode } from './api/reading'

vi.mock('./api/auth', () => ({ checkHealth: vi.fn(), currentIdentity: vi.fn(), login: vi.fn(), logout: vi.fn(), parentUnlock: vi.fn(), register: vi.fn() }))
vi.mock('./api/profiles', () => ({ listProfiles: vi.fn(async () => []), deleteProfile: vi.fn() }))
vi.mock('./api/storybooks', () => ({ getStoryVersion: vi.fn(), listStorybooks: vi.fn(), recommendStorybooks: vi.fn() }))
vi.mock('./api/reading', () => ({ getReadingSession: vi.fn(), addReadingEvent: vi.fn(), createReadingSession: vi.fn(), deleteReadingSession: vi.fn(), getDeletionStatus: vi.fn(), listReadingSessions: vi.fn(), updateReadingMode: vi.fn() }))

vi.mock('./api/client', async importOriginal => {
  const original = await importOriginal()
  return { ...original, apiRequest: (path, options) => {
    if (!path.startsWith('/reading-history/')) return original.apiRequest(path, options)
    if (path.startsWith('/reading-history/sessions?')) return historyRead(path).then(sessions => growthHistoryResponse(path, sessions))
    if (path.startsWith('/reading-history/books?')) return historySummary(path).then(sessions => growthHistoryResponse(path, sessions))
    return Promise.resolve(growthHistoryResponse(path, []))
  } }
})

const historyRead = vi.fn()
const historySummary = vi.fn()
const book = { storyVersionId: 88, title: '书架上的绘本', status: 'PUBLISHED', pages: [{ pageNumber: 1, text: '只在授权时可读的正文' }] }
const firstPage = Array.from({ length: 30 }, (_, i) => ({ ...book, storyVersionId: i + 1, title: '绘本' + (i + 1) }))
const missing = () => new ApiError('资源不可用', { status: 404, code: 'RESOURCE_NOT_FOUND' })
const uncertainDelete = () => new ApiError('连接中断', { code: 'REQUEST_OUTCOME_UNKNOWN' })
const historyRow = (readingSessionId, visitedPageNumbers) => ({ readingSessionId, storyVersionId: 88, childProfileId: 7, status: 'FINISHED', mode: 'PARENT_CHILD', visitedPageNumbers, revision: 2 })
let wrapper

function holdBookshelfPage(pageToHold) {
  localStorage.setItem('zhiya.account', 'parent-a')
  localStorage.setItem('zhiya.selectedBookId', 'version-63')
  const catalog = Array.from({ length: 63 }, (_, i) => ({
    ...book,
    storyVersionId: i + 1,
    title: '绘本' + (i + 1),
  }))
  let releasePage
  const pendingPage = new Promise((resolve) => { releasePage = resolve })
  listStorybooks.mockImplementation(async ({ page, pageSize }) => {
    if (page === pageToHold) await pendingPage
    return catalog.slice((page - 1) * pageSize, page * pageSize)
  })
  return releasePage
}

async function open(path) {
  window.history.replaceState({}, '', '/#' + path)
  const flipBook = { template: '<div />', methods: { showPage() {} } }
  wrapper = await mountApp({ global: { stubs: { BookCarousel: true, FlipBook: flipBook } } })
  await flushPromises()
}

beforeEach(() => {
  vi.resetModules()
  vi.resetAllMocks()
  localStorage.clear()
  sessionStorage.clear()
  currentIdentity.mockResolvedValue({ role: 'GUARDIAN', accountId: 1 })
  listStorybooks.mockResolvedValue([book])
  getStoryVersion.mockResolvedValue(book)
  recommendStorybooks.mockResolvedValue([])
  listReadingSessions.mockResolvedValue([])
  historyRead.mockResolvedValue([])
  historySummary.mockResolvedValue([])
  listProfiles.mockImplementation(async () => ['#account/growth', '#account/shelf'].includes(location.hash) ? [{ childProfileId: 7 }] : [])
  getDeletionStatus.mockResolvedValue(false)
})
afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
})

it('reaches growth through the four main entries and seven account sections', async () => {
  await open('home')
  const top = wrapper.findAll('.top-nav button')
  expect(top.map(button => button.text())).toEqual(['首页', '绘本馆', '创作工坊', '个人中心'])
  await top[3].trigger('click')
  await vi.waitFor(() => expect(wrapper.get('.account-nav .active').text()).toBe('个人中心首页'))
  const sections = wrapper.findAll('.account-nav button')
  expect(sections.map(button => button.text())).toEqual(['个人中心首页', '个人资料', '儿童档案', '我的书架', '成长记录', '记忆小屋', '阅读计划'])
  await sections[4].trigger('click')
  await vi.waitFor(() => expect(wrapper.get('.family-growth-history h2').text()).toBe('阅读足迹'))
  expect(location.hash).toBe('#account/growth')
})

it('opens cold-start growth history without restoring a hidden bookshelf', async () => {
  holdBookshelfPage(1)
  historyRead.mockResolvedValue([historyRow(11, [1])])
  await open('account/growth')

  expect(listStorybooks).not.toHaveBeenCalled()
  expect(wrapper.get('.top-nav [aria-current="page"]').text()).toBe('个人中心')
  expect(wrapper.get('.top-nav').text()).not.toContain('成长记录')
  const growthNav = wrapper.findAll('.account-nav button').find(button => button.text() === '成长记录')
  await growthNav.trigger('click')
  await flushPromises()
  expect(wrapper.get('.family-history-table tbody tr').text()).toContain('#11')
  expect(historyRead).toHaveBeenCalledTimes(1)

  expect(listStorybooks).not.toHaveBeenCalled()
  expect(historyRead).toHaveBeenCalledTimes(1)
})

it('opens the saved summary from a finished history row', async () => {
  const finished = { ...historyRow(11, [1]), currentPage: 1 }
  historyRead.mockResolvedValue([finished])
  getReadingSession.mockResolvedValue({ session: finished, events: [], report: { status: 'READY', summary: '今天读了第一页' } })
  listStorybooks.mockResolvedValue([book])
  await open('account/growth')
  await wrapper.get('.family-history-table tbody button.secondary').trigger('click')
  await vi.waitFor(() => expect(wrapper.text()).toContain('今天读了第一页'))
  expect(getReadingSession).toHaveBeenCalledWith(11)
  expect(createReadingSession).not.toHaveBeenCalled()
})

it('restores the server account ID and session list on a direct bookshelf visit', async () => {
  listReadingSessions.mockResolvedValue([{
    ...historyRow(11, [1]), currentPage: 1, status: 'IN_PROGRESS',
  }])
  await open('account/shelf')
  expect(wrapper.get('.account-person').text()).toContain('账号 ID 1')
  const resume = wrapper.findAll('button').find(button => button.text() === '继续阅读')
  expect(resume.exists()).toBe(true)
  expect(listReadingSessions).toHaveBeenCalledOnce()
})

it('previews, saves and resets a guardian avatar in the account scope', async () => {
  localStorage.setItem('zhiya.guardianAvatar.2', 'whale')
  await open('account/profile')
  const edit = () => wrapper.get('.family-profile-avatar-actions button')
  const options = () => wrapper.findAll('.profile-avatar-options button')
  const modalButton = (label) => wrapper.get('[role=dialog]').findAll('button').find(button => button.text() === label)

  expect(wrapper.find('.site-header .profile-avatar-preset').exists()).toBe(false)
  await edit().trigger('click')
  expect(options()).toHaveLength(7)
  await options()[1].trigger('click')
  expect(wrapper.get('.profile-avatar-preview .profile-avatar-preset').exists()).toBe(true)
  expect(wrapper.find('.site-header .profile-avatar-preset').exists()).toBe(false)
  await modalButton('取消').trigger('click')
  expect(localStorage.getItem('zhiya.guardianAvatar.1')).toBeNull()

  await edit().trigger('click')
  await options()[1].trigger('click')
  await modalButton('保存头像').trigger('click')
  expect(localStorage.getItem('zhiya.guardianAvatar.1')).toBe('bear')
  expect(wrapper.get('.site-header .profile-avatar-preset').exists()).toBe(true)
  expect(wrapper.get('.account-person .profile-avatar-preset').exists()).toBe(true)
  expect(wrapper.get('.family-profile-avatar-actions .profile-avatar-preset').exists()).toBe(true)

  await edit().trigger('click')
  expect(options()[1].attributes('aria-pressed')).toBe('true')
  await options()[6].trigger('click')
  await modalButton('保存头像').trigger('click')
  expect(localStorage.getItem('zhiya.guardianAvatar.1')).toBeNull()
  expect(localStorage.getItem('zhiya.guardianAvatar.2')).toBe('whale')
  expect(wrapper.find('.site-header .profile-avatar-preset').exists()).toBe(false)
})

it('keeps the children’s avatar presets and saved images separate from a guardian and siblings', async () => {
  localStorage.setItem('zhiya.guardianAvatar.1', 'bear')
  localStorage.setItem('zhiya.childAvatar.1.8', 'fawn')
  listProfiles.mockResolvedValue([{ childProfileId: 7, nickname: '小芽' }, { childProfileId: 8, nickname: '小雨' }])
  await open('account/children')
  const [first, second] = wrapper.findAll('.child-card')
  await first.get('button[aria-label="为小芽更换头像"]').trigger('click')
  const picker = wrapper.get('[role=dialog]')
  expect(picker.text()).toContain('更换儿童头像')
  expect(picker.findAll('.profile-avatar-options button > span:last-child').map(label => label.text())).toEqual(
    ['小熊猫', '小鹿', '小企鹅', '小象', '小猫', '小狗', '昵称首字'],
  )
  await picker.findAll('.profile-avatar-options button')[4].trigger('click')
  await picker.findAll('button').find(button => button.text() === '保存头像').trigger('click')
  expect(localStorage.getItem('zhiya.childAvatar.1.7')).toBe('kitten')
  expect(localStorage.getItem('zhiya.childAvatar.1.8')).toBe('fawn')
  expect(localStorage.getItem('zhiya.guardianAvatar.1')).toBe('bear')
  expect(first.get('.profile-avatar-preset').attributes('data-kind')).toBe('child')
  expect(second.get('.profile-avatar-preset').attributes('data-kind')).toBe('child')
  expect(wrapper.get('.site-header .profile-avatar-preset').attributes('data-kind')).toBe('guardian')
})

it('opens cold-start book details after identity verification while the bookshelf restores', async () => {
  const releaseSecondPage = holdBookshelfPage(2)
  let verifyIdentity
  currentIdentity.mockReturnValueOnce(new Promise((resolve) => { verifyIdentity = resolve }))
  getStoryVersion.mockResolvedValue(book)
  await open('detail/88')

  expect(wrapper.find('.detail-page .reader-loading').exists()).toBe(true)
  expect(wrapper.find('.detail-page .detail-card').exists()).toBe(false)
  expect(wrapper.find('.detail-page .empty-state').exists()).toBe(false)
  expect(getStoryVersion).not.toHaveBeenCalled()

  verifyIdentity({ role: 'GUARDIAN', accountId: 1 })
  await flushPromises()
  expect(listStorybooks.mock.calls.map(([query]) => query.page)).toEqual([1, 2])
  expect(wrapper.get('.detail-card h1').text()).toBe(book.title)
  expect(getStoryVersion.mock.calls).toEqual([[88]])

  releaseSecondPage()
  await flushPromises()
  expect(listStorybooks.mock.calls.map(([query]) => query.page)).toEqual([1, 2, 3])
  await wrapper.get('.detail-toolbar button').trigger('click')
  await vi.waitFor(() => expect(wrapper.get('.library-feature-copy h2').text()).toBe('绘本63'))
})

it('opens cold-start API details when the version ID matches a local preview', async () => {
  const releaseSecondPage = holdBookshelfPage(2)
  const serverBook = { ...book, storyVersionId: 1001, title: '服务端绘本1001' }
  let releaseFirstPage
  let releaseDetails
  listStorybooks.mockReturnValueOnce(new Promise((resolve) => { releaseFirstPage = resolve }))
  getStoryVersion.mockReturnValueOnce(new Promise((resolve) => { releaseDetails = resolve }))
  await open('detail/1001')

  expect(listStorybooks.mock.calls.map(([query]) => query.page)).toEqual([1])
  expect(wrapper.find('.detail-page .reader-loading').exists()).toBe(true)
  expect(wrapper.find('.detail-page .detail-card').exists()).toBe(false)

  releaseFirstPage([serverBook, ...firstPage.slice(1)])
  await flushPromises()
  expect(listStorybooks.mock.calls.map(([query]) => query.page)).toEqual([1, 2])
  expect(getStoryVersion.mock.calls).toEqual([[1001]])
  expect(wrapper.find('.detail-page .reader-loading').exists()).toBe(true)

  releaseDetails(serverBook)
  await flushPromises()
  expect(wrapper.get('.detail-card h1').text()).toBe(serverBook.title)
  expect(listStorybooks.mock.calls.map(([query]) => query.page)).toEqual([1, 2])

  releaseSecondPage()
  await flushPromises()
  expect(getStoryVersion).toHaveBeenCalledTimes(1)
})

it('displays the 31st book when a guardian loads the next library page', async () => {
  listStorybooks.mockResolvedValueOnce(firstPage).mockResolvedValueOnce([{ ...book, storyVersionId: 31, title: '第31本绘本' }])
  await open('library')
  expect(wrapper.get('.library-feature-copy h2').text()).toBe('绘本1')
  await wrapper.findAll('button').find((button) => button.text() === '加载更多绘本').trigger('click')
  await flushPromises()
  expect(wrapper.get('.library-feature-copy h2').text()).toBe('第31本绘本')
  expect(wrapper.text()).not.toContain('加载更多绘本')
  expect(listStorybooks.mock.calls.map(([query]) => query.page)).toEqual([1, 2])
})

it('retains the library after a failed append and retries the same page', async () => {
  listStorybooks.mockResolvedValueOnce(firstPage).mockRejectedValueOnce(new Error('请求超时')).mockResolvedValueOnce([])
  await open('library')
  const more = () => wrapper.findAll('button').find((button) => button.text() === '加载更多绘本')
  await more().trigger('click')
  await flushPromises()
  expect(wrapper.get('[role="alert"]').text()).toContain('请求超时')
  expect(wrapper.get('.library-feature-copy h2').text()).toBe('绘本1')
  await more().trigger('click')
  await flushPromises()
  expect(listStorybooks.mock.calls.map(([query]) => query.page)).toEqual([1, 2, 2])
  expect(wrapper.get('.library-feature-copy h2').text()).toBe('绘本1')
  expect(more()).toBeUndefined()
})

it('starts a new filtered library at page one and discards a late unfiltered page', async () => {
  let finishOldRequest
  listStorybooks.mockResolvedValueOnce(firstPage)
    .mockReturnValueOnce(new Promise((resolve) => { finishOldRequest = resolve }))
    .mockResolvedValueOnce([book])
  await open('library')
  const button = (label) => wrapper.findAll('button').find((item) => item.text() === label)
  await button('加载更多绘本').trigger('click')
  await button('年龄').trigger('click')
  await button('4–5 岁').trigger('click')
  await flushPromises()
  finishOldRequest([{ ...book, storyVersionId: 31, title: '旧筛选下的绘本' }])
  await flushPromises()
  expect(listStorybooks.mock.calls.map(([{ page, ageBand }]) => [page, ageBand])).toEqual([
    [1, undefined], [2, undefined], [1, 'AGE_4_5'],
  ])
  expect(wrapper.get('.library-feature-copy h2').text()).toBe(book.title)
  expect(button('加载更多绘本')).toBeUndefined()
})

it.each(['start', 'profile lookup'])('keeps the new filtered shelf when the old %s response arrives late', async (pending) => {
  const profiles = [{ childProfileId: 7 }]
  listProfiles.mockResolvedValue(profiles)
  const newShelf = Array.from({ length: 60 }, (_, i) => ({ ...book, storyVersionId: i + 1, title: '新书' + (i + 1) }))
  listStorybooks.mockImplementation(async ({ ageBand, page, pageSize }) => (
    ageBand === 'AGE_5_6' ? newShelf.slice((page - 1) * pageSize, page * pageSize) : [book]
  ))
  let rejectStart
  createReadingSession.mockReturnValueOnce(new Promise((_, reject) => { rejectStart = reject }))
  await open('library')
  const button = (label) => wrapper.findAll('button').find((item) => item.text() === label)
  await button('年龄').trigger('click')
  await button('3–4 岁').trigger('click')
  await flushPromises()
  await button('开始阅读').trigger('click')
  expect(createReadingSession).toHaveBeenCalledWith({
    childProfileId: 7, storyVersionId: book.storyVersionId, clientRequestId: expect.stringMatching(/^create-reading-.+$/),
  })
  let finishLookup
  if (pending === 'profile lookup') {
    listProfiles.mockReturnValueOnce(new Promise((resolve) => { finishLookup = resolve }))
    rejectStart(missing())
    await flushPromises()
    expect(listProfiles).toHaveBeenCalledTimes(2)
  }

  await button('5–6 岁').trigger('click')
  await flushPromises()
  await button('加载更多绘本').trigger('click')
  await flushPromises()
  const carousel = wrapper.getComponent({ name: 'BookCarousel' })
  carousel.vm.$emit('select', carousel.props('books')[31].id)
  await flushPromises()
  expect(wrapper.get('.library-feature-copy h2').text()).toBe('新书32')

  if (pending === 'start') rejectStart(missing())
  else finishLookup(profiles)
  await flushPromises()
  expect(carousel.props('books').map((item) => item.storyVersionId)).toEqual(newShelf.map((item) => item.storyVersionId))
  expect(wrapper.get('.library-feature-copy h2').text()).toBe('新书32')
  expect(listStorybooks.mock.calls.map(([{ ageBand, page }]) => [ageBand, page])).toEqual([
    [undefined, 1], ['AGE_3_4', 1], ['AGE_5_6', 1], ['AGE_5_6', 2],
  ])
})

it('hides withdrawn details and removes the stale version when returning to the library', async () => {
  listStorybooks.mockResolvedValueOnce([book]).mockResolvedValue([])
  getStoryVersion.mockRejectedValueOnce(missing())
  await open('detail/88')
  expect(getStoryVersion).toHaveBeenCalledWith(88)
  expect(wrapper.text()).toContain('绘本暂不可用')
  expect(wrapper.text()).not.toContain(book.pages[0].text)
  expect(wrapper.text()).not.toContain('开始阅读')
  await wrapper.get('.detail-toolbar button').trigger('click')
  await vi.waitFor(() => expect(wrapper.find('.library-page').exists()).toBe(true))
  expect(wrapper.text()).not.toContain(book.title)
})

it.each(['old list first', 'refreshed list first'])('refreshes the cold-start shelf after a withdrawn detail 404 (%s)', async (order) => {
  localStorage.setItem('zhiya.account', 'parent-a')
  const availableBook = { ...book, storyVersionId: 89, title: '仍可阅读的绘本' }
  let finishOldList
  let finishRefreshedList
  let rejectDetails
  listStorybooks.mockReturnValueOnce(new Promise((resolve) => { finishOldList = resolve }))
    .mockReturnValueOnce(new Promise((resolve) => { finishRefreshedList = resolve }))
  getStoryVersion.mockReturnValueOnce(new Promise((_, reject) => { rejectDetails = reject }))
  await open('detail/88')

  const shelfQuery = { page: 1, pageSize: 30, ageBand: undefined, topic: undefined }
  expect(listStorybooks.mock.calls).toEqual([[shelfQuery]])
  expect(getStoryVersion.mock.calls).toEqual([[88]])
  expect(wrapper.find('.detail-page .reader-loading').exists()).toBe(true)

  rejectDetails(missing())
  await flushPromises()
  expect(wrapper.text()).toContain('绘本暂不可用')
  expect(wrapper.find('.detail-card').exists()).toBe(false)
  expect(listStorybooks.mock.calls).toEqual([[shelfQuery], [shelfQuery]])

  await wrapper.get('.detail-toolbar button').trigger('click')
  await vi.waitFor(() => expect(wrapper.find('.library-page').exists()).toBe(true))
  const shelfVersions = () => {
    const carousel = wrapper.findComponent({ name: 'BookCarousel' })
    return carousel.exists() ? carousel.props('books').map(({ storyVersionId }) => storyVersionId) : []
  }
  expect(shelfVersions()).not.toContain(88)
  expect(wrapper.text()).not.toContain(book.title)

  if (order === 'old list first') {
    finishOldList([book])
    await flushPromises()
    expect(shelfVersions()).not.toContain(88)
    expect(wrapper.text()).not.toContain(book.title)
    finishRefreshedList([availableBook])
  } else {
    finishRefreshedList([availableBook])
    await flushPromises()
    expect(shelfVersions()).toEqual([89])
    expect(wrapper.get('.library-feature-copy h2').text()).toBe(availableBook.title)
    finishOldList([book])
  }

  await flushPromises()
  expect(shelfVersions()).toEqual([89])
  expect(wrapper.get('.library-feature-copy h2').text()).toBe(availableBook.title)
  expect(wrapper.text()).not.toContain(book.title)
  expect(listStorybooks.mock.calls).toEqual([[shelfQuery], [shelfQuery]])
})

it('refreshes the cold-start shelf when the withdrawn detail 404 arrives after leaving', async () => {
  localStorage.setItem('zhiya.account', 'parent-a')
  const availableBook = { ...book, storyVersionId: 89, title: '仍可阅读的绘本' }
  let finishOldList
  let finishRefreshedList
  let rejectDetails
  listStorybooks.mockReturnValueOnce(new Promise((resolve) => { finishOldList = resolve }))
    .mockReturnValueOnce(new Promise((resolve) => { finishRefreshedList = resolve }))
  getStoryVersion.mockReturnValueOnce(new Promise((_, reject) => { rejectDetails = reject }))
  await open('detail/88')
  expect(getStoryVersion.mock.calls).toEqual([[88]])
  expect(wrapper.find('.detail-page .reader-loading').exists()).toBe(true)

  await wrapper.get('.detail-toolbar button').trigger('click')
  await vi.waitFor(() => expect(wrapper.find('.library-page').exists()).toBe(true))
  const shelfQuery = { page: 1, pageSize: 30, ageBand: undefined, topic: undefined }
  expect(listStorybooks.mock.calls).toEqual([[shelfQuery]])

  rejectDetails(missing())
  await flushPromises()
  expect(listStorybooks.mock.calls).toEqual([[shelfQuery], [shelfQuery]])
  expect(wrapper.find('.detail-page').exists()).toBe(false)
  expect(wrapper.text()).not.toContain('绘本暂不可用')
  expect(wrapper.text()).not.toContain('资源不可用')
  finishOldList([book])
  await flushPromises()
  const shelfVersions = () => {
    const carousel = wrapper.findComponent({ name: 'BookCarousel' })
    return carousel.exists() ? carousel.props('books').map(({ storyVersionId }) => storyVersionId) : []
  }
  expect(shelfVersions()).not.toContain(88)
  expect(wrapper.text()).not.toContain(book.title)

  finishRefreshedList([availableBook])
  await flushPromises()
  expect(shelfVersions()).toEqual([89])
  expect(wrapper.get('.library-feature-copy h2').text()).toBe(availableBook.title)
  expect(wrapper.text()).not.toContain(book.title)
  expect(wrapper.text()).not.toContain('资源不可用')
  expect(listStorybooks.mock.calls).toEqual([[shelfQuery], [shelfQuery]])
})

it('shelf coherence: refreshes the old shelf after switching from withdrawn detail 88 to detail 89', async () => {
  localStorage.setItem('zhiya.account', 'parent-a')
  const availableBook = { ...book, storyVersionId: 89, title: '仍可阅读的绘本' }
  let finishOldList
  let rejectDetails
  listStorybooks.mockReturnValueOnce(new Promise((resolve) => { finishOldList = resolve }))
    .mockResolvedValueOnce([availableBook])
  getStoryVersion.mockReturnValueOnce(new Promise((_, reject) => { rejectDetails = reject }))
    .mockResolvedValueOnce(availableBook)
  await open('detail/88')
  expect(getStoryVersion.mock.calls).toEqual([[88]])

  window.history.replaceState({}, '', '/#detail/89')
  window.dispatchEvent(new HashChangeEvent('hashchange'))
  await flushPromises()
  expect(getStoryVersion.mock.calls).toEqual([[88], [89]])
  expect(wrapper.get('.detail-card h1').text()).toBe(availableBook.title)

  rejectDetails(missing())
  await flushPromises()
  expect(listStorybooks.mock.calls.map(([query]) => query.page)).toEqual([1, 1])
  expect(wrapper.get('.detail-card h1').text()).toBe(availableBook.title)
  expect(wrapper.text()).not.toContain('资源不可用')

  finishOldList([book, availableBook])
  await wrapper.get('.detail-toolbar button').trigger('click')
  await vi.waitFor(() => expect(wrapper.get('.library-feature-copy h2').text()).toBe(availableBook.title))
  expect(wrapper.getComponent({ name: 'BookCarousel' }).props('books').map(({ storyVersionId }) => storyVersionId))
    .toEqual([89])
})

it('superseded detail 404 keeps the same book after a newer detail request succeeds', async () => {
  localStorage.setItem('zhiya.account', 'parent-a')
  let rejectOldDetails
  getStoryVersion.mockReturnValueOnce(new Promise((_, reject) => { rejectOldDetails = reject }))
    .mockResolvedValueOnce(book)
  await open('detail/88')
  expect(getStoryVersion.mock.calls).toEqual([[88]])

  await wrapper.get('.detail-toolbar button').trigger('click')
  await vi.waitFor(() => expect(wrapper.get('.library-feature-copy h2').text()).toBe(book.title))
  await wrapper.findAll('button').find((button) => button.text() === '查看详情').trigger('click')
  await vi.waitFor(() => expect(wrapper.get('.detail-card h1').text()).toBe(book.title))
  expect(getStoryVersion.mock.calls).toEqual([[88], [88]])

  rejectOldDetails(missing())
  await flushPromises()
  expect(listStorybooks).toHaveBeenCalledTimes(1)
  expect(wrapper.get('.detail-card h1').text()).toBe(book.title)
  expect(wrapper.text()).not.toContain('资源不可用')

  await wrapper.get('.detail-toolbar button').trigger('click')
  await vi.waitFor(() => expect(wrapper.get('.library-feature-copy h2').text()).toBe(book.title))
  expect(wrapper.getComponent({ name: 'BookCarousel' }).props('books').map(({ storyVersionId }) => storyVersionId))
    .toEqual([88])
  expect(wrapper.text()).not.toContain('资源不可用')
})

it.each(['404 first', '503 first'])('rechecks the shelf after a superseded detail 404 and a newer 503 (%s)', async (order) => {
  localStorage.setItem('zhiya.account', 'parent-a')
  const availableBook = { ...book, storyVersionId: 89, title: '仍可阅读的绘本' }
  listStorybooks.mockResolvedValueOnce([book, availableBook]).mockResolvedValueOnce([availableBook])
  let rejectOldDetails
  let rejectNewDetails
  getStoryVersion.mockReturnValueOnce(new Promise((_, reject) => { rejectOldDetails = reject }))
    .mockReturnValueOnce(new Promise((_, reject) => { rejectNewDetails = reject }))
  await open('detail/88')

  await wrapper.get('.detail-toolbar button').trigger('click')
  await vi.waitFor(() => expect(wrapper.get('.library-feature-copy h2').text()).toBe(book.title))
  await wrapper.findAll('button').find((button) => button.text() === '查看详情').trigger('click')
  await vi.waitFor(() => expect(getStoryVersion.mock.calls).toEqual([[88], [88]]))
  const unavailable = new ApiError('暂不可用', { status: 503 })
  if (order === '404 first') {
    rejectOldDetails(missing())
    await flushPromises()
    expect(wrapper.find('.detail-page .reader-loading').exists()).toBe(true)
    rejectNewDetails(unavailable)
  } else {
    rejectNewDetails(unavailable)
    await flushPromises()
    rejectOldDetails(missing())
  }

  await flushPromises()
  expect(wrapper.get('.toast.show.error').text()).toContain('服务暂不可用')
  expect(wrapper.find('.detail-card').exists()).toBe(false)
  await wrapper.get('.detail-toolbar button').trigger('click')
  await vi.waitFor(() => expect(wrapper.get('.library-feature-copy h2').text()).toBe(availableBook.title))
  expect(wrapper.getComponent({ name: 'BookCarousel' }).props('books').map(({ storyVersionId }) => storyVersionId))
    .toEqual([89])
  expect(listStorybooks.mock.calls.map(([{ page }]) => page)).toEqual([1, 1])
})

it('keeps version 88 when the superseded detail 404 arrives before a newer success', async () => {
  localStorage.setItem('zhiya.account', 'parent-a')
  let rejectOldDetails
  let resolveNewDetails
  getStoryVersion.mockReturnValueOnce(new Promise((_, reject) => { rejectOldDetails = reject }))
    .mockReturnValueOnce(new Promise((resolve) => { resolveNewDetails = resolve }))
  await open('detail/88')

  await wrapper.get('.detail-toolbar button').trigger('click')
  await vi.waitFor(() => expect(wrapper.get('.library-feature-copy h2').text()).toBe(book.title))
  await wrapper.findAll('button').find((button) => button.text() === '查看详情').trigger('click')
  await vi.waitFor(() => expect(getStoryVersion.mock.calls).toEqual([[88], [88]]))

  rejectOldDetails(missing())
  await flushPromises()
  expect(wrapper.find('.detail-page .reader-loading').exists()).toBe(true)
  expect(wrapper.find('.toast.show.error').exists()).toBe(false)
  const updatedBook = { ...book, title: '最新详情' }
  resolveNewDetails(updatedBook)
  await flushPromises()
  expect(wrapper.get('.detail-card h1').text()).toBe(updatedBook.title)

  await wrapper.get('.detail-toolbar button').trigger('click')
  await vi.waitFor(() => expect(wrapper.get('.library-feature-copy h2').text()).toBe(book.title))
  expect(wrapper.getComponent({ name: 'BookCarousel' }).props('books').map(({ storyVersionId }) => storyVersionId))
    .toEqual([88])
  expect(listStorybooks).toHaveBeenCalledTimes(1)
})

it('shelf coherence: refreshes after leaving detail while the same shelf restores its second page', async () => {
  const releaseSecondPage = holdBookshelfPage(2)
  let finishFirstPage
  let rejectDetails
  listStorybooks.mockReturnValueOnce(new Promise((resolve) => { finishFirstPage = resolve }))
  getStoryVersion.mockReturnValueOnce(new Promise((_, reject) => { rejectDetails = reject }))
  await open('detail/88')
  expect(getStoryVersion.mock.calls).toEqual([[88]])

  await wrapper.get('.detail-toolbar button').trigger('click')
  await vi.waitFor(() => expect(wrapper.find('.library-page').exists()).toBe(true))
  finishFirstPage([book, ...firstPage.slice(1)])
  await flushPromises()
  expect(listStorybooks.mock.calls.map(([query]) => query.page)).toEqual([1, 2])
  const shelfVersions = () => wrapper.getComponent({ name: 'BookCarousel' }).props('books')
    .map(({ storyVersionId }) => storyVersionId)
  expect(shelfVersions()).toContain(88)

  rejectDetails(missing())
  await flushPromises()
  expect(listStorybooks.mock.calls.map(([query]) => query.page)).toEqual([1, 2, 1, 2])
  expect(shelfVersions()).not.toContain(88)
  expect(wrapper.text()).not.toContain('资源不可用')

  releaseSecondPage()
  await flushPromises()
  expect(listStorybooks.mock.calls.map(([query]) => query.page)).toEqual([1, 2, 1, 2, 3])
  expect(shelfVersions()).not.toContain(88)
  expect(wrapper.get('.library-feature-copy h2').text()).toBe('绘本63')
})

it('shelf coherence: rechecks the pending shelf when reading creation returns 404 for a valid profile', async () => {
  localStorage.setItem('zhiya.account', 'parent-a')
  listProfiles.mockResolvedValue([{ childProfileId: 7 }])
  const availableBook = { ...book, storyVersionId: 89, title: '仍可阅读的绘本' }
  let finishOldList
  listStorybooks.mockReturnValueOnce(new Promise((resolve) => { finishOldList = resolve }))
    .mockResolvedValueOnce([availableBook])
  getStoryVersion.mockResolvedValueOnce(book)
  createReadingSession.mockRejectedValueOnce(missing())
  await open('detail/88')
  expect(wrapper.get('.detail-card h1').text()).toBe(book.title)
  expect(listStorybooks.mock.calls.map(([query]) => query.page)).toEqual([1])

  await wrapper.get('.detail-actions .primary').trigger('click')
  await flushPromises()
  expect(createReadingSession).toHaveBeenCalledExactlyOnceWith({
    storyVersionId: 88, childProfileId: 7, clientRequestId: expect.stringMatching(/^create-reading-.+$/),
  })
  expect(listProfiles).toHaveBeenCalledTimes(2)
  expect(listStorybooks.mock.calls.map(([query]) => query.page)).toEqual([1, 1])

  finishOldList([book, availableBook])
  await wrapper.get('.detail-toolbar button').trigger('click')
  await vi.waitFor(() => expect(wrapper.get('.library-feature-copy h2').text()).toBe(availableBook.title))
  expect(wrapper.getComponent({ name: 'BookCarousel' }).props('books').map(({ storyVersionId }) => storyVersionId))
    .toEqual([89])
})

it('shelf coherence: preserves a different saved book on page three after a detail 404', async () => {
  const releaseSecondPage = holdBookshelfPage(2)
  getStoryVersion.mockRejectedValueOnce(missing())
  await open('detail/88')
  expect(wrapper.get('.detail-page .empty-state h2').text()).toBe('绘本暂不可用')
  expect(listStorybooks.mock.calls.map(([query]) => query.page)).toEqual([1, 2, 1, 2])

  releaseSecondPage()
  await flushPromises()
  expect(listStorybooks.mock.calls.map(([query]) => query.page)).toEqual([1, 2, 1, 2, 3])
  await wrapper.get('.detail-toolbar button').trigger('click')
  await vi.waitFor(() => expect(wrapper.get('.library-feature-copy h2').text()).toBe('绘本63'))
  expect(localStorage.getItem('zhiya.selectedBookId')).toBe('version-63')
})

it.each([
  { savedBookId: 'version-63', restoredPages: [1, 2, 3], expectedTitle: '绘本63', expectedSavedBookId: 'version-63' },
  { savedBookId: 'version-88', restoredPages: [1], expectedTitle: '绘本1', expectedSavedBookId: null },
])('shelf coherence: refresh after restored selection $savedBookId', async ({ savedBookId, restoredPages, expectedTitle, expectedSavedBookId }) => {
  localStorage.setItem('zhiya.account', 'parent-a')
  localStorage.setItem('zhiya.selectedBookId', savedBookId)
  const catalog = [
    book,
    ...firstPage,
    ...Array.from({ length: 33 }, (_, index) => ({
      ...book, storyVersionId: index + 31, title: '绘本' + (index + 31),
    })),
  ]
  listStorybooks.mockImplementation(async ({ page, pageSize }) => catalog.slice((page - 1) * pageSize, page * pageSize))
  let rejectDetails
  getStoryVersion.mockReturnValueOnce(new Promise((_, reject) => { rejectDetails = reject }))

  await open('detail/88')
  const { zhiya } = await import('./stores/useZhiya')
  const requestedPages = () => listStorybooks.mock.calls.map(([query]) => query.page)
  expect(getStoryVersion.mock.calls).toEqual([[88]])
  expect(requestedPages()).toEqual(restoredPages)
  expect(zhiya.selectedBookId).toBe(savedBookId)
  expect(zhiya.books.some(({ storyVersionId }) => storyVersionId === 88)).toBe(true)

  catalog.shift()
  rejectDetails(missing())
  await flushPromises()
  expect(wrapper.get('.detail-page .empty-state h2').text()).toBe('绘本暂不可用')
  await wrapper.get('.detail-toolbar button').trigger('click')
  await vi.waitFor(() => expect(wrapper.get('.library-feature-copy h2').text()).toBe(expectedTitle))

  if (expectedSavedBookId) expect(requestedPages()).toEqual([1, 2, 3, 1, 2, 3])
  const shelf = wrapper.getComponent({ name: 'BookCarousel' })
  expect(shelf.props('books').map(({ storyVersionId }) => storyVersionId)).not.toContain(88)
  expect(localStorage.getItem('zhiya.selectedBookId')).toBe(expectedSavedBookId)
})

it.each([
  ['detail', false], ['detail', true], ['start', true],
])('recovers a withdrawn book’s shifted neighbour via %s (end already seen: %s)', async (entry, endSeen) => {
  listProfiles.mockResolvedValue([{ childProfileId: 7 }])
  const catalog = [...firstPage, { ...book, storyVersionId: 31, title: '绘本31' }]
  listStorybooks.mockImplementation(async ({ page, pageSize }) => catalog.slice((page - 1) * pageSize, page * pageSize))
  await open('library')
  const button = (label) => wrapper.findAll('button').find((item) => item.text() === label)
  await button('年龄').trigger('click')
  await button('4–5 岁').trigger('click')
  await flushPromises()

  catalog.shift()
  if (endSeen) {
    await button('加载更多绘本').trigger('click')
    await flushPromises()
    expect(button('加载更多绘本')).toBeUndefined()
  }
  if (entry === 'detail') {
    getStoryVersion.mockRejectedValueOnce(missing())
    await button('查看详情').trigger('click')
    await vi.waitFor(() => expect(wrapper.text()).toContain('绘本暂不可用'))
    await wrapper.get('.detail-toolbar button').trigger('click')
    await vi.waitFor(() => expect(wrapper.find('.library-page').exists()).toBe(true))
  } else {
    createReadingSession.mockRejectedValueOnce(missing())
    await button('开始阅读').trigger('click')
    await flushPromises()
    expect(createReadingSession).toHaveBeenCalledTimes(1)
    expect(createReadingSession).toHaveBeenCalledWith({
      storyVersionId: 1, childProfileId: 7, clientRequestId: expect.stringMatching(/^create-reading-.+$/),
    })
    expect(button('加载更多绘本')).toBeDefined()
  }
  await button('加载更多绘本').trigger('click')
  await flushPromises()

  expect(wrapper.getComponent({ name: 'BookCarousel' }).props('books').map((item) => item.storyVersionId))
    .toEqual(catalog.map((item) => item.storyVersionId))
  expect(button('加载更多绘本')).toBeUndefined()
  expect(listStorybooks.mock.calls.map(([{ page, ageBand }]) => [page, ageBand])).toEqual([
    [1, undefined], ...(endSeen ? [1, 2, 1, 2] : [1, 1, 2]).map((page) => [page, 'AGE_4_5']),
  ])
})

it('keeps the second shelf page until the guardian selects a replacement for a deleted profile', async () => {
  const remaining = [{ childProfileId: 8, nickname: '小雨' }, { childProfileId: 9, nickname: '小禾' }]
  listProfiles.mockResolvedValueOnce([{ childProfileId: 7 }, ...remaining]).mockResolvedValue(remaining)
  const catalog = Array.from({ length: 60 }, (_, i) => ({ ...book, storyVersionId: i + 1, title: '绘本' + (i + 1) }))
  listStorybooks.mockImplementation(async ({ page, pageSize }) => catalog.slice((page - 1) * pageSize, page * pageSize))
  createReadingSession.mockRejectedValueOnce(missing()).mockResolvedValueOnce({ readingSessionId: 55 })
  const session = { readingSessionId: 55, storyVersionId: 32, currentPage: 1, revision: 1, status: 'IN_PROGRESS', visitedPageNumbers: [1] }
  getReadingSession.mockResolvedValue({ session, events: [], report: null })
  getStoryVersion.mockResolvedValue(catalog[31])
  await open('library')
  const button = (label) => wrapper.findAll('button').find((item) => item.text() === label)
  await button('加载更多绘本').trigger('click')
  await flushPromises()
  const carousel = wrapper.getComponent({ name: 'BookCarousel' })
  carousel.vm.$emit('select', carousel.props('books')[31].id)
  await flushPromises()
  await button('开始阅读').trigger('click')
  await flushPromises()
  expect(carousel.props('books')).toHaveLength(60)
  expect(wrapper.get('.library-feature-copy h2').text()).toBe('绘本32')
  expect(wrapper.get('[role="status"]').text()).toContain('重新选择')

  await button('开始阅读').trigger('click')
  await vi.waitFor(() => expect(wrapper.find('.child-card').exists()).toBe(true))
  expect(wrapper.get('.child-switch').text()).toContain('选择儿童档案')
  expect(wrapper.find('.child-card.active').exists()).toBe(false)
  expect(createReadingSession).toHaveBeenCalledTimes(1)
  const chosen = wrapper.findAll('.child-card').find((card) => card.get('h2').text() === '小禾')
  await chosen.findAll('button').find(button => button.text() === '切换使用').trigger('click')
  await button('绘本馆').trigger('click')
  await vi.waitFor(() => expect(wrapper.find('.library-feature-copy h2').text()).toBe('绘本32'))
  await button('开始阅读').trigger('click')
  await vi.waitFor(() => expect(location.hash).toBe('#reader/55'))
  expect(createReadingSession.mock.calls.map(([input]) => input)).toEqual([
    { childProfileId: 7, storyVersionId: 32, clientRequestId: expect.stringMatching(/^create-reading-.+$/) },
    { childProfileId: 9, storyVersionId: 32, clientRequestId: expect.stringMatching(/^create-reading-.+$/) },
  ])
  expect(createReadingSession.mock.calls[0][0].clientRequestId)
    .not.toBe(createReadingSession.mock.calls[1][0].clientRequestId)
  expect(listStorybooks.mock.calls.map(([query]) => query.page)).toEqual([1, 2])
})

it('preserves the shelf when the profile lookup fails after a reading 404', async () => {
  listProfiles.mockResolvedValueOnce([{ childProfileId: 7 }]).mockRejectedValueOnce(new ApiError('暂不可用', { status: 503 }))
  createReadingSession.mockRejectedValueOnce(missing())
  await open('library')
  await wrapper.findAll('button').find((item) => item.text() === '开始阅读').trigger('click')
  await flushPromises()
  expect(wrapper.get('[role="status"]').text()).toContain('服务暂不可用')
  expect(wrapper.get('.library-feature-copy h2').text()).toBe(book.title)
  expect(listStorybooks).toHaveBeenCalledTimes(1)
  expect(createReadingSession).toHaveBeenCalledTimes(1)
})

it('retries the shelf refresh when the profile is valid and the catalog is unavailable', async () => {
  listProfiles.mockResolvedValue([{ childProfileId: 7 }])
  listStorybooks.mockResolvedValueOnce([book]).mockRejectedValueOnce(new ApiError('书架暂不可用', { status: 503 }))
    .mockResolvedValueOnce([book])
  createReadingSession.mockRejectedValueOnce(missing())
  await open('library')
  const button = (label) => wrapper.findAll('button').find((item) => item.text() === label)
  await button('开始阅读').trigger('click')
  await flushPromises()
  expect(wrapper.get('.library-feature-copy h2').text()).toBe(book.title)
  expect(wrapper.get('[role="alert"]').text()).toContain('书架暂不可用')
  await button('重新加载书架').trigger('click')
  await flushPromises()
  expect(listStorybooks.mock.calls.map(([query]) => query.page)).toEqual([1, 1, 1])
  expect(wrapper.get('.library-feature-copy h2').text()).toBe(book.title)
  expect(createReadingSession).toHaveBeenCalledTimes(1)
})

it('retains the filtered shelf after a failed withdrawal refresh and retries page one', async () => {
  let failRefresh
  const remaining = [...firstPage.slice(1), { ...book, storyVersionId: 31, title: '绘本31' }]
  listStorybooks.mockResolvedValueOnce(firstPage).mockResolvedValueOnce(firstPage)
    .mockReturnValueOnce(new Promise((_, reject) => { failRefresh = reject }))
    .mockResolvedValueOnce(remaining)
  await open('library')
  const button = (label) => wrapper.findAll('button').find((item) => item.text() === label)
  const books = () => wrapper.getComponent({ name: 'BookCarousel' }).props('books').map((item) => item.storyVersionId)
  await button('年龄').trigger('click')
  await button('4–5 岁').trigger('click')
  await flushPromises()
  getStoryVersion.mockRejectedValueOnce(missing())
  await button('查看详情').trigger('click')
  await vi.waitFor(() => expect(wrapper.text()).toContain('绘本暂不可用'))
  await wrapper.get('.detail-toolbar button').trigger('click')
  await vi.waitFor(() => expect(wrapper.find('.library-page').exists()).toBe(true))

  failRefresh(new ApiError('书架暂不可用', { status: 503 }))
  await flushPromises()
  expect(books()).toEqual(firstPage.slice(1).map((item) => item.storyVersionId))
  expect(wrapper.get('[role="alert"]').text()).toContain('书架暂不可用')
  await button('重新加载书架').trigger('click')
  await flushPromises()
  expect(books()).toEqual(remaining.map((item) => item.storyVersionId))
  expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  expect(listStorybooks.mock.calls.map(([{ page, ageBand }]) => [page, ageBand])).toEqual([
    [1, undefined], [1, 'AGE_4_5'], [1, 'AGE_4_5'], [1, 'AGE_4_5'],
  ])
})

it('allows an explicitly labelled local preview to open without fetching API details', async () => {
  listStorybooks.mockResolvedValue([])
  await open('detail/1001')
  expect(wrapper.get('.detail-card').text()).toContain('设计预览')
  expect(getStoryVersion).not.toHaveBeenCalled()
})

it('shows that the reader is restoring while guardian identity is checked on refresh', async () => {
  localStorage.setItem('zhiya.account', 'parent-a')
  let finishIdentityCheck
  currentIdentity.mockReturnValueOnce(new Promise((resolve) => { finishIdentityCheck = resolve }))
  getReadingSession.mockResolvedValue(handoffSession('PARENT_CHILD'))
  getStoryVersion.mockResolvedValue(book)

  await open('reader/55')
  const loading = wrapper.get('.reader-page').text()
  expect(loading).toContain('正在恢复阅读会话')
  expect(loading).not.toContain('阅读会话暂时不可用')
  expect(getReadingSession).not.toHaveBeenCalled()

  finishIdentityCheck({ role: 'GUARDIAN', accountId: 1 })
  await flushPromises()
  expect(wrapper.get('.reader-heading').text()).toContain(book.title)
  expect(wrapper.text()).not.toContain('正在恢复阅读会话')
})

it('retries a temporary reader book failure on the original route', async () => {
  localStorage.setItem('zhiya.account', 'parent-a')
  listProfiles.mockResolvedValue([{ childProfileId: 7 }])
  listStorybooks.mockResolvedValue([firstPage[0]])
  getReadingSession.mockResolvedValue(handoffSession('PARENT_CHILD'))
  getStoryVersion.mockRejectedValueOnce(new ApiError('绘本详情暂不可用', { status: 503 }))
    .mockResolvedValueOnce(book)

  await open('reader/55')
  expect(getStoryVersion.mock.calls).toEqual([[88]])
  expect(wrapper.find('.reader-heading').exists()).toBe(false)
  expect(location.hash).toBe('#reader/55')
  const retry = wrapper.findAll('.reader-page button').find((button) => button.text() === '重试加载')
  expect(retry).toBeDefined()
  await retry.trigger('click')
  await flushPromises()

  expect(location.hash).toBe('#reader/55')
  expect(wrapper.get('.reader-heading').text()).toContain(book.title)
  expect(wrapper.getComponent({ name: 'ReaderPage' }).props('session').readingSessionId).toBe(55)
  expect(getStoryVersion.mock.calls).toEqual([[88], [88]])
  expect(getReadingSession.mock.calls.every(([id]) => id === 55)).toBe(true)
  expect(createReadingSession).not.toHaveBeenCalled()
  expect(addReadingEvent).toHaveBeenCalledOnce()
  expect(addReadingEvent.mock.calls[0][1]).toMatchObject({ eventType: 'STARTED', expectedRevision: 0 })
  expect(updateReadingMode).not.toHaveBeenCalled()
  expect(deleteReadingSession).not.toHaveBeenCalled()
})

it('returns from an unavailable session to the library', async () => {
  getReadingSession.mockRejectedValueOnce(missing())
  await open('reader/999')
  const empty = wrapper.get('.reader-page .empty-state')
  expect(empty.text()).toContain('阅读会话暂时不可用')
  await empty.get('button').trigger('click')
  await vi.waitFor(() => expect(wrapper.find('.library-page').exists()).toBe(true))
  expect(location.hash).toBe('#library')
})

it('lets the user explicitly start again if a terminal 504 left the session in CREATED', async () => {
  const created = { readingSessionId: 55, storyVersionId: 88, currentPage: 1, revision: 0, status: 'CREATED', visitedPageNumbers: [] }
  getReadingSession.mockResolvedValue({ session: created, events: [], report: null })
  addReadingEvent.mockRejectedValueOnce(new ApiError('unknown', { status: 504, code: 'REQUEST_OUTCOME_UNKNOWN' }))
    .mockResolvedValueOnce({ revision: 1 })
  await open('reader/55')
  const writes = addReadingEvent.mock.calls.map(([, event]) => event)
  expect(writes).toHaveLength(1)
  expect(writes[0]).toMatchObject({ eventType: 'STARTED', expectedRevision: 0, pageNumber: 1 })
  const retry = wrapper.findAll('.reader-heading button').find(button => button.text() === '重试同步阅读')
  expect(retry).toBeDefined()
  await retry.trigger('click')
  await flushPromises()
  expect(addReadingEvent).toHaveBeenCalledTimes(2)
  expect(addReadingEvent.mock.calls[1][1].clientEventId).not.toBe(addReadingEvent.mock.calls[0][1].clientEventId)
  expect(wrapper.text()).not.toContain('重试同步阅读')
})

it('routes a child credential to the restricted handoff even from the home route', async () => {
  currentIdentity.mockResolvedValue({ role: 'CHILD' })
  await open('home')
  expect(currentIdentity).toHaveBeenCalled()
  expect(listProfiles).not.toHaveBeenCalled()
  await vi.waitFor(() => expect(location.hash).toBe('#child'))
  expect(wrapper.find('.child-handoff-page').exists()).toBe(true)
  expect(wrapper.find('.site-header').exists()).toBe(false)
  expect(listStorybooks).not.toHaveBeenCalled()
})

it('routes a guardian credential away from a stale child handoff link', async () => {
  await open('child/99')
  expect(location.hash).toBe('#account/overview')
  expect(wrapper.find('.child-handoff-page').exists()).toBe(false)
  expect(wrapper.find('.site-header').exists()).toBe(true)
})

it('restores the remembered child handoff when an old child link is reopened', async () => {
  sessionStorage.setItem('zhiya.childHandoffSessionId', '55')
  currentIdentity.mockResolvedValue({ role: 'CHILD' })
  getReadingSession.mockResolvedValueOnce({
    session: {
      readingSessionId: 55,
      storyVersionId: 88,
      currentPage: 1,
      visitedPageNumbers: [1],
      status: 'CREATED',
      revision: 0,
      expiresAt: '2026-11-18T08:00:00Z',
    },
    events: [],
    report: null,
  })
  getStoryVersion.mockResolvedValueOnce(book)
  await open('child/999')
  await vi.waitFor(() => expect(location.hash).toBe('#child/55'))
  expect(getReadingSession).toHaveBeenCalledWith(55)
  expect(getReadingSession).not.toHaveBeenCalledWith(999)
  expect(wrapper.get('.child-handoff-page').text()).toContain(book.title)
})

it.each([
  ['child/55', 'sessionStorage', '55'],
  ['child/55', null, '55'],
  ['home', 'localStorage', '55'],
])('allows a guardian to unlock after the reading time expires on #%s (%s)', async (path, storage, id) => {
  if (storage) window[storage].setItem('zhiya.childHandoffSessionId', id)
  currentIdentity.mockRejectedValueOnce(new ApiError('请先登录', { status: 401, code: 'AUTH_REQUIRED' }))
  parentUnlock.mockResolvedValueOnce({ accountId: 7 })
  await open(path)
  expect(location.hash).toBe('#child/' + id)
  expect(wrapper.find('.site-header').exists()).toBe(false)
  expect(getReadingSession).not.toHaveBeenCalled()
  expect(listStorybooks).not.toHaveBeenCalled()
  const form = wrapper.get('.child-handoff-unlock')
  await form.get('input[autocomplete="username"]').setValue('parent-test')
  await form.get('input[type="password"]').setValue('password123')
  await form.trigger('submit')
  await flushPromises()
  expect(parentUnlock).toHaveBeenCalledOnce()
  expect(location.hash).toBe('#account/overview')
  expect(wrapper.find('.child-handoff-page').exists()).toBe(false)
  expect(localStorage.getItem('zhiya.childHandoffSessionId')).toBeNull()
  expect(sessionStorage.getItem('zhiya.childHandoffSessionId')).toBeNull()
})

it('restores the guardian view on focus after another tab unlocks it', async () => {
  currentIdentity.mockRejectedValueOnce(new ApiError('仅限家长操作', { status: 403, code: 'FORBIDDEN' }))
  await open('child')
  expect(wrapper.find('.site-header').exists()).toBe(false)
  window.dispatchEvent(new Event('focus'))
  await flushPromises()
  expect(location.hash).toBe('#account/overview')
  expect(wrapper.find('.site-header').exists()).toBe(true)
  expect(parentUnlock).not.toHaveBeenCalled()
})

it('restores a finished reader route reached while login is pending', async () => {
  vi.stubEnv('MODE', 'public')
  try {
    const finished = { ...historyRow(55, [1]), currentPage: 1, mode: 'PARENT_CHILD' }
    currentIdentity.mockRejectedValueOnce(new ApiError('请先登录', { status: 401, code: 'AUTH_REQUIRED' }))
    getReadingSession.mockResolvedValue({ session: finished, events: [], report: { status: 'READY', summary: '今天读完了这本绘本' } })
    let completeLogin
    login.mockReturnValueOnce(new Promise((resolve) => { completeLogin = resolve }))
    await open('auth')

    const form = wrapper.get('.auth-card')
    await form.get('input[autocomplete="username"]').setValue('parent-test')
    await form.get('input[type="password"]').setValue('password123')
    await form.trigger('submit')
    await flushPromises()
    expect(login).toHaveBeenCalledTimes(1)

    window.history.replaceState({}, '', '/#reader/55')
    window.dispatchEvent(new HashChangeEvent('hashchange'))
    await flushPromises()
    expect(getReadingSession).not.toHaveBeenCalled()

    completeLogin({ data: { accountId: 1 } })
    await flushPromises()
    expect(location.hash).toBe('#reader/55')
    expect(wrapper.text()).toContain('今天读完了这本绘本')
    expect(getReadingSession).toHaveBeenCalledExactlyOnceWith(55)
    expect(createReadingSession).not.toHaveBeenCalled()
  } finally {
    vi.unstubAllEnvs()
  }
})

it('loads growth history after reaching it while login is pending', async () => {
  vi.stubEnv('MODE', 'public')
  try {
    currentIdentity.mockRejectedValueOnce(new ApiError('请先登录', { status: 401, code: 'AUTH_REQUIRED' }))
    historyRead.mockResolvedValue([historyRow(55, [1])])
    let completeLogin
    login.mockReturnValueOnce(new Promise((resolve) => { completeLogin = resolve }))
    await open('auth')

    const form = wrapper.get('.auth-card')
    await form.get('input[autocomplete="username"]').setValue('parent-test')
    await form.get('input[type="password"]').setValue('password123')
    await form.trigger('submit')
    await flushPromises()
    expect(login).toHaveBeenCalledOnce()

    window.history.replaceState({}, '', '/#account/growth')
    window.dispatchEvent(new HashChangeEvent('hashchange'))
    await flushPromises()
    expect(historyRead).not.toHaveBeenCalled()

    completeLogin({ data: { accountId: 1 } })
    await flushPromises()
    expect(location.hash).toBe('#account/growth')
    expect(historyRead).toHaveBeenCalledOnce()
    const row = wrapper.get('.family-history-table tbody tr')
    expect(row.text()).toContain('#55')
    expect(row.get('button.secondary').text()).toContain('查看小结')
  } finally {
    vi.unstubAllEnvs()
  }
})

it('keeps a fresh anonymous visit on login and offers unlock if the server identifies a child device', async () => {
  currentIdentity.mockRejectedValueOnce(new ApiError('请先登录', { status: 401, code: 'AUTH_REQUIRED' }))
  login.mockRejectedValueOnce(new ApiError('请先通过家长解锁退出儿童模式', { status: 403, code: 'FORBIDDEN' }))
  await open('auth')
  const form = wrapper.get('.auth-card')
  await form.get('input[autocomplete="username"]').setValue('parent-test')
  await form.get('input[type="password"]').setValue('password123')
  await form.trigger('submit')
  await flushPromises()
  expect(wrapper.find('.child-handoff-unlock').exists()).toBe(true)
  expect(parentUnlock).not.toHaveBeenCalled()
})

it('keeps the login form and its error visible when credentials are rejected', async () => {
  currentIdentity.mockRejectedValueOnce(new ApiError('请先登录', { status: 401, code: 'AUTH_REQUIRED' }))
  login.mockRejectedValueOnce(new ApiError('账号或密码错误', { status: 401, code: 'INVALID_CREDENTIALS' }))
  await open('auth')
  const form = wrapper.get('.auth-card')
  await form.get('input[autocomplete="username"]').setValue('parent-test')
  await form.get('input[type="password"]').setValue('wrong-password')
  await form.trigger('submit')
  await flushPromises()
  expect(wrapper.get('.auth-card .form-error').text()).toBe('账号或密码错误')
  expect(wrapper.get('.auth-card input[autocomplete="username"]').element.value).toBe('parent-test')
})

it('restricts an open guardian tab when another tab enters child mode', async () => {
  await open('account/children')
  await wrapper.get('.site-header .fullscreen-toggle').trigger('click')
  expect(document.documentElement.getAttribute('data-zhiya-fullscreen')).toBe('viewport')
  localStorage.setItem('zhiya.childHandoffSessionId', '55')
  currentIdentity.mockRejectedValueOnce(new ApiError('仅限家长操作', { status: 403, code: 'FORBIDDEN' }))
  getReadingSession.mockResolvedValueOnce({ session: { readingSessionId: 55, storyVersionId: 88 }, events: [] })
  getStoryVersion.mockResolvedValueOnce(book)
  window.dispatchEvent(new Event('focus'))
  await flushPromises()
  expect(location.hash).toBe('#child/55')
  expect(wrapper.find('.site-header').exists()).toBe(false)
  expect(wrapper.find('.child-handoff-unlock').exists()).toBe(true)
  const exit = wrapper.get('.standalone-fullscreen-exit button')
  expect(exit.attributes('aria-label')).toBe('退出视口模式')
  await exit.trigger('click')
  expect(document.documentElement.hasAttribute('data-zhiya-fullscreen')).toBe(false)
})

it('closes a completed deletion before refreshing the visible profiles', async () => {
  let finishProfiles
  listProfiles.mockResolvedValueOnce([{ childProfileId: 7, nickname: '小芽' }])
  listProfiles.mockReturnValueOnce(new Promise(resolve => { finishProfiles = resolve }))
  await open('account/children')
  await wrapper.get('.child-card button.danger').trigger('click')
  await wrapper.get('[role="dialog"] button.danger').trigger('click')
  await flushPromises()
  expect(deleteProfile).toHaveBeenCalledWith(7)
  expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
  expect(wrapper.find('.child-card').exists()).toBe(false)
  finishProfiles([])
  await flushPromises()
  expect(wrapper.find('.account-data-error').exists()).toBe(false)
  expect(listReadingSessions).not.toHaveBeenCalled()
  expect(listProfiles).toHaveBeenCalledTimes(2)
  expect(deleteProfile).toHaveBeenCalledOnce()
})

it('replaces an open guardian dialog and its history when a different parent signs in in another tab', async () => {
  localStorage.setItem('zhiya.account', 'parent-a')
  listProfiles.mockResolvedValueOnce([{ childProfileId: 7, nickname: '小芽' }])
  historyRead.mockResolvedValueOnce([historyRow(11, [1])])
  await open('account/growth')
  await wrapper.get('.family-history-table tbody button.danger').trigger('click')
  expect(wrapper.get('[role="dialog"]').text()).toContain('阅读记录 #11')

  let finishProfiles
  listProfiles.mockReturnValueOnce(new Promise(resolve => { finishProfiles = resolve }))
  localStorage.setItem('zhiya.account', 'parent-b')
  window.dispatchEvent(new StorageEvent('storage', { key: 'zhiya.account', storageArea: localStorage }))
  await flushPromises()
  expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
  expect(wrapper.find('.family-history-table tbody tr').exists()).toBe(false)
  expect(wrapper.text()).not.toContain('小芽')
  listStorybooks.mockResolvedValueOnce([{ ...book, storyVersionId: 99, title: '小禾的绘本' }])
  historyRead.mockResolvedValueOnce([{ ...historyRow(22, [1, 2]), storyVersionId: 99, title: '小禾的绘本' }])
  finishProfiles([{ childProfileId: 8, nickname: '小禾' }])
  await flushPromises()
  expect(wrapper.get('.account-person').text()).toContain('parent-b')
  await wrapper.get('.child-switch select').setValue('8')
  await flushPromises()
  const rows = wrapper.get('.family-history-table tbody')
  expect(rows.text()).toContain('小禾的绘本')
  expect(rows.text()).toContain('#22')
  expect(rows.text()).not.toContain('#11')
  expect(deleteReadingSession).not.toHaveBeenCalled()
})

const deletionCases = [
  { kind: 'profile', section: 'children', row: '.child-card', items: [{ childProfileId: 7 }, { childProfileId: 8 }], read: listProfiles, remove: deleteProfile },
  { kind: 'session', section: 'growth', row: '.family-history-table tbody tr', items: [historyRow(11, [1]), historyRow(12, [1, 2])], read: historyRead, reconcile: listReadingSessions, remove: deleteReadingSession },
]

it.each(deletionCases)('reconciles a lost reply or a 404 for a $kind deletion', async ({ section, row, items, read, reconcile = read, remove }) => {
  read.mockResolvedValueOnce(items).mockResolvedValueOnce(items.slice(1)).mockResolvedValueOnce([])
  if (reconcile !== read) reconcile.mockResolvedValueOnce(items.slice(1))
  remove.mockRejectedValueOnce(uncertainDelete()).mockRejectedValueOnce(missing())
  await open('account/' + section)
  for (let i = 0; i < items.length; i++) {
    await wrapper.get(row + ' button.danger').trigger('click')
    await wrapper.get('[role="dialog"] button.danger').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(wrapper.findAll(row)).toHaveLength(items.length - i - 1)
    expect(remove).toHaveBeenCalledTimes(i + 1)
    expect(read).toHaveBeenCalledTimes(i + 2)
  }
})

it.each(deletionCases)('only queries after an uncertain $kind deletion until its presence is confirmed', async ({ section, row, items, read, reconcile = read, remove }) => {
  read.mockResolvedValue(items)
  await open('account/' + section)
  remove.mockRejectedValueOnce(uncertainDelete())
  reconcile.mockResolvedValue(items).mockRejectedValueOnce(new ApiError('暂不可用', { status: 503 }))
  await wrapper.get(row + ' button.danger').trigger('click')
  await wrapper.get('[role="dialog"] button.danger').trigger('click')
  await flushPromises()
  expect(wrapper.get('[role="dialog"] button.primary').text()).toBe('重新核对删除结果')
  await wrapper.get('[role="dialog"] .modal-close').trigger('click')
  await wrapper.get(row + ' button.danger').trigger('click')
  expect(wrapper.find('[role="dialog"] button.danger').exists()).toBe(false)
  await wrapper.get('[role="dialog"] button.primary').trigger('click')
  await flushPromises()
  expect(wrapper.get('[role="dialog"]').text()).toContain('目标仍在列表中')
  expect(remove).toHaveBeenCalledOnce()
  read.mockResolvedValue(items.slice(1))
  await wrapper.get('[role="dialog"] button.danger').trigger('click')
  await flushPromises()
  expect(remove).toHaveBeenCalledTimes(2)
  expect(wrapper.findAll(row)).toHaveLength(1)
})

it('shows retry controls instead of a deleted overview record when refresh fails', async () => {
  const previous = [historyRow(11, [1])]
  listProfiles.mockResolvedValue([{ childProfileId: 7 }])
  historyRead.mockResolvedValueOnce(previous).mockRejectedValueOnce(offline())
  historySummary.mockResolvedValueOnce(previous).mockRejectedValueOnce(offline())
  await open('account/overview')
  await wrapper.get('.hub-sessions button.danger').trigger('click')
  await wrapper.get('[role="dialog"] button.danger').trigger('click')
  await flushPromises()
  expect(deleteReadingSession).toHaveBeenCalledOnce()
  expect(wrapper.find('.hub-sessions').exists()).toBe(false)
  expect(wrapper.get('.hub-highlights [role=alert]').text()).toContain('阅读统计暂未更新')
  const retry = wrapper.findAll('[role=alert]').find(item => item.text().includes('阅读记录暂未更新'))
  await retry.get('button').trigger('click')
  await flushPromises()
  expect(wrapper.find('.hub-highlights [role=alert]').exists()).toBe(false)
  expect(wrapper.text()).toContain('这个档案还没有阅读记录')
})

it('retries homepage totals for the surviving child after profile deletion', async () => {
  const section = 'overview'
  const survivors = [historyRow(12, [1, 2])]
  listProfiles.mockResolvedValueOnce([{ childProfileId: 7 }, { childProfileId: 8 }]).mockResolvedValue([{ childProfileId: 8 }])
  historySummary.mockResolvedValueOnce([historyRow(11, [1])])
  await open('account/' + section)
  const highlights = () => wrapper.get('.hub-highlights')
  const values = () => highlights().findAll('dd strong').map(value => value.text())
  const route = async (part) => {
    window.history.replaceState({}, '', '/#account/' + part)
    window.dispatchEvent(new HashChangeEvent('hashchange'))
    await flushPromises()
  }
  expect(values()).toEqual(['1', '1', '1'])
  await route('children')
  await wrapper.get('.child-card button.danger').trigger('click')
  await wrapper.get('[role="dialog"] button.danger').trigger('click')
  await flushPromises()
  historySummary.mockRejectedValueOnce(new ApiError('暂不可用', { status: 503 }))
  await route(section)
  expect(values()).toEqual([])
  expect(historySummary).toHaveBeenCalledTimes(1)
  await wrapper.get('.child-switch select').setValue('8')
  await flushPromises()
  expect(highlights().get('[role=alert]').text()).toContain('阅读统计暂未更新')
  expect(values()).toEqual([])
  let finishSummary
  historySummary.mockReturnValueOnce(new Promise(resolve => { finishSummary = resolve }))
  await highlights().get('button').trigger('click')
  expect(highlights().text()).toContain('正在读取阅读亮点')
  finishSummary(survivors)
  await flushPromises()
  expect(values()).toEqual(['1', '1', '2'])
  expect(historySummary).toHaveBeenLastCalledWith(expect.stringContaining('childProfileId=8'))
  await route('children')
  historySummary.mockResolvedValueOnce([])
  await route(section)
  expect(values()).toEqual(Array(3).fill('0'))
  expect(deleteProfile).toHaveBeenCalledOnce()
})

const childOnly = () => new ApiError('仅限家长', { status: 403, code: 'FORBIDDEN' })
const offline = () => new ApiError('暂不可用', { status: 503 })
const handoffSession = mode => ({
  session: { readingSessionId: 55, storyVersionId: 88, currentPage: 1, mode, status: 'CREATED', visitedPageNumbers: [], revision: 0 },
  events: [], report: null,
})

it.each(['child', 'guardian'])('reconciles a lost mode-change response and restores the confirmed %s view', async role => {
  getReadingSession.mockResolvedValue(handoffSession('PARENT_CHILD'))
  getStoryVersion.mockResolvedValue(book)
  await open('reader/setup/55')
  expect(addReadingEvent).not.toHaveBeenCalled()
  expect(wrapper.find('[aria-labelledby="child-mode-title"]').exists()).toBe(true)
  updateReadingMode.mockRejectedValueOnce(uncertainDelete())
  currentIdentity.mockRejectedValueOnce(offline())
  await wrapper.get('[aria-labelledby="child-mode-title"] button.primary').trigger('click')
  await flushPromises()
  expect(location.hash).toBe('#child/55')
  expect(wrapper.find('.site-header').exists()).toBe(false)
  expect(wrapper.find('.child-handoff-unlock').exists()).toBe(false)
  expect(wrapper.get('.child-handoff-loading').text()).toContain('重新核对设备身份')
  if (role === 'child') currentIdentity.mockRejectedValueOnce(childOnly())
  getReadingSession.mockResolvedValue(handoffSession(role === 'child' ? 'CHILD_SOLO' : 'PARENT_CHILD'))
  await wrapper.get('.child-handoff-loading button').trigger('click')
  await flushPromises()
  expect(location.hash).toBe(role === 'child' ? '#child/55' : '#reader/55')
  expect(wrapper.find('.site-header').exists()).toBe(role === 'guardian')
  expect(wrapper.find('.child-handoff-unlock').exists()).toBe(role === 'child')
  expect(getReadingSession).toHaveBeenLastCalledWith(55)
  expect(updateReadingMode).toHaveBeenCalledOnce()
  expect(parentUnlock).not.toHaveBeenCalled()
})

it.each(['child', 'guardian'])('reconciles a lost unlock response using only reads before restoring the %s', async role => {
  currentIdentity.mockRejectedValueOnce(childOnly())
  getReadingSession.mockResolvedValue(handoffSession('CHILD_SOLO'))
  getStoryVersion.mockResolvedValue(book)
  await open('child/55')
  const form = wrapper.get('.child-handoff-unlock')
  await form.get('[autocomplete="username"]').setValue('parent-a')
  await form.get('[type="password"]').setValue('password123')
  parentUnlock.mockImplementationOnce(async () => {
    if (role === 'guardian') document.cookie = 'zhiya_csrf=fixture-after-unlock; path=/'
    throw uncertainDelete()
  })
  currentIdentity.mockRejectedValueOnce(offline())
  await form.trigger('submit')
  await flushPromises()
  expect(wrapper.find('.child-handoff-unlock').exists()).toBe(false)
  expect(wrapper.get('.child-handoff-loading').text()).toContain('服务暂不可用')
  if (role === 'child') currentIdentity.mockRejectedValueOnce(childOnly())
  await wrapper.get('.child-handoff-loading button').trigger('click')
  await flushPromises()
  if (role === 'guardian') {
    document.cookie = 'zhiya_csrf=; Max-Age=0; path=/'
    expect(wrapper.find('.child-handoff-unlock').exists()).toBe(false)
    expect(wrapper.get('.account-person').text()).toContain('parent-a')
    expect(listStorybooks).not.toHaveBeenCalled()
  }
  expect(location.hash).toBe(role === 'child' ? '#child/55' : '#account/overview')
  expect(wrapper.find('.child-handoff-unlock').exists()).toBe(role === 'child')
  expect(parentUnlock).toHaveBeenCalledOnce()
  expect(updateReadingMode).not.toHaveBeenCalled()
})

it('keeps an unlisted deletion actionable after a reload until the owner explicitly confirms it', async () => {
  localStorage.setItem('zhiya.account', 'parent-a')
  historyRead.mockResolvedValueOnce([historyRow(11, [1])])
  deleteReadingSession.mockRejectedValueOnce(uncertainDelete())
  getDeletionStatus.mockResolvedValue(true)
  await open('account/growth')
  await wrapper.get('.family-history-table tbody button.danger').trigger('click')
  await wrapper.get('[role="dialog"] button.danger').trigger('click')
  await flushPromises()
  expect(wrapper.get('[role="dialog"]').text()).toContain('仍保存在当前账号')
  await wrapper.get('.modal-close').trigger('click')
  wrapper.unmount()
  vi.resetModules()
  await open('account/growth')
  expect(wrapper.get('.account-data-error').text()).toContain('阅读记录 #11')
  await wrapper.get('.account-data-error button').trigger('click')
  await wrapper.get('[role="dialog"] button.primary').trigger('click')
  await flushPromises()
  expect(getDeletionStatus.mock.calls).toEqual([[11], [11]])
  expect(deleteReadingSession).toHaveBeenCalledOnce()
  await wrapper.get('[role="dialog"] button.danger').trigger('click')
  await flushPromises()
  expect(deleteReadingSession.mock.calls).toEqual([[11], [11]])
  expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
  expect(wrapper.find('.account-data-error').exists()).toBe(false)
  expect(sessionStorage.getItem('zhiya.pendingSessionDeletes')).toBeNull()
})

it('finishes on an authoritative DELETE 404 even if the history refresh fails', async () => {
  historyRead.mockResolvedValueOnce([historyRow(11, [1])]).mockRejectedValueOnce(offline())
  deleteReadingSession.mockRejectedValueOnce(missing())
  await open('account/growth')
  await wrapper.get('.family-history-table tbody button.danger').trigger('click')
  await wrapper.get('[role="dialog"] button.danger').trigger('click')
  await flushPromises()
  expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
  expect(wrapper.get('.account-data-error').text()).toContain('服务暂不可用')
  expect(getDeletionStatus).not.toHaveBeenCalled()
  expect(deleteReadingSession).toHaveBeenCalledOnce()
})

it('reconciles a legacy account reminder after the session has disappeared', async () => {
  localStorage.setItem('zhiya.account', 'parent-a')
  sessionStorage.setItem('zhiya.pendingSessionDeletes', JSON.stringify({ account: 'parent-a', ids: [11] }))
  listProfiles.mockResolvedValue([])
  getDeletionStatus.mockResolvedValue(false)
  await open('account/growth')
  const reminder = wrapper.get('.account-data-error')
  expect(reminder.text()).toContain('当前账号')
  expect(reminder.text()).toContain('阅读记录 #11')
  await reminder.get('button').trigger('click')
  await wrapper.get('[role="dialog"] button.primary').trigger('click')
  await flushPromises()
  expect(getDeletionStatus.mock.calls).toEqual([[11]])
  expect(deleteReadingSession).not.toHaveBeenCalled()
  expect(wrapper.find('.account-data-error').exists()).toBe(false)
  expect(sessionStorage.getItem('zhiya.pendingSessionDeletes')).toBeNull()
})

it('discards deletion reminders saved for a different guardian', async () => {
  sessionStorage.setItem('zhiya.pendingSessionDeletes', JSON.stringify({ account: 'parent-a', ids: [11] }))
  localStorage.setItem('zhiya.account', 'parent-b')
  await open('account/growth')
  expect(wrapper.text()).not.toContain('阅读记录 #11')
  expect(sessionStorage.getItem('zhiya.pendingSessionDeletes')).toBeNull()
})

it.each([undefined, 'unavailable'])('retains an unlisted deletion if the status lookup is %s', async result => {
  historyRead.mockResolvedValueOnce([historyRow(11, [1])])
  deleteReadingSession.mockRejectedValueOnce(uncertainDelete())
  if (result === 'unavailable') getDeletionStatus.mockRejectedValueOnce(offline())
  else getDeletionStatus.mockResolvedValueOnce(result)
  await open('account/growth')
  await wrapper.get('.family-history-table tbody button.danger').trigger('click')
  await wrapper.get('[role="dialog"] button.danger').trigger('click')
  await flushPromises()
  expect(wrapper.find('[role="dialog"] button.danger').exists()).toBe(false)
  await wrapper.get('[role="dialog"] button.primary').trigger('click')
  await flushPromises()
  expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
  expect(deleteReadingSession).toHaveBeenCalledOnce()
})

it.each([
  ['204', 7], ['204', 8], ['unknown', 7], ['unknown', 8],
])('closes only the deleted profile draft after %s when editing #%i', async (reply, editedId) => {
  const profiles = [{ childProfileId: 7, nickname: '小芽' }, { childProfileId: 8, nickname: '小禾' }]
  listProfiles.mockResolvedValueOnce(profiles).mockResolvedValue([profiles[1]])
  if (reply === 'unknown') deleteProfile.mockRejectedValueOnce(uncertainDelete())
  await open('account/children')
  const editingCard = wrapper.findAll('.child-card').find(card => card.text().includes('档案编号 · #' + editedId))
  await editingCard.findAll('button').find(button => button.text() === '编辑档案').trigger('click')
  await wrapper.get('form.profile-form input').setValue('未保存的草稿')
  await wrapper.get('.child-card button.danger').trigger('click')
  await wrapper.get('[role="dialog"] button.danger').trigger('click')
  await flushPromises()
  expect(wrapper.find('form.profile-form').exists()).toBe(editedId === 8)
  if (editedId === 8) expect(wrapper.get('form.profile-form input').element.value).toBe('未保存的草稿')
  expect(deleteProfile).toHaveBeenCalledOnce()
})
