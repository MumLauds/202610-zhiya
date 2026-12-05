import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../api/client'
import * as auth from '../api/auth'
import * as profiles from '../api/profiles'
import * as books from '../api/storybooks'
import * as reading from '../api/reading'
import * as adminApi from '../api/admin'
import * as storyWorkshop from '../api/storyWorkshop'

vi.mock('../api/auth', () => ({
  checkHealth: vi.fn(),
  currentIdentity: vi.fn(),
  login: vi.fn(),
  logout: vi.fn(),
  parentUnlock: vi.fn(),
  register: vi.fn(),
}))
vi.mock('../api/profiles', () => ({
  listProfiles: vi.fn(),
  createProfile: vi.fn(),
  updateProfile: vi.fn(),
  deleteProfile: vi.fn(),
}))
vi.mock('../api/storybooks', () => ({
  listStorybooks: vi.fn(),
  getStoryVersion: vi.fn(),
  recommendStorybooks: vi.fn(),
}))
vi.mock('../api/reading', () => ({
  createReadingSession: vi.fn(),
  getReadingSession: vi.fn(),
  addReadingEvent: vi.fn(),
  requestReadingGuidance: vi.fn(),
  chooseReadingBranch: vi.fn(),
  completeReadingSession: vi.fn(),
  listReadingSessions: vi.fn(),
  deleteReadingSession: vi.fn(),
  getDeletionStatus: vi.fn(),
  updateReadingMode: vi.fn(),
}))
vi.mock('../api/admin', () => ({
  listAdminStoryVersions: vi.fn(),
  listAdminKnowledge: vi.fn(),
  createAdminStory: vi.fn(),
  updateAdminStoryStatus: vi.fn(),
  createAdminKnowledge: vi.fn(),
  updateAdminKnowledge: vi.fn(),
}))
vi.mock('../api/storyWorkshop', () => ({
  generateStory: vi.fn(),
  approveStoryVersion: vi.fn(),
  getReviewDraft: vi.fn(),
}))

const draft = {
  storybookId: 21,
  storyVersionId: 31,
  versionNumber: 1,
  title: '月光下的小兔',
  status: 'PENDING_REVIEW',
  pages: [
    { pageNumber: 1, text: '第一页', imageRef: 'asset-31-page-1', defaultNextPageNumber: 2 },
    { pageNumber: 2, text: '第二页', imageRef: 'asset-31-page-2', defaultNextPageNumber: 3 },
    { pageNumber: 3, text: '第三页', imageRef: 'asset-31-page-3', defaultNextPageNumber: 4 },
    { pageNumber: 4, text: '第四页', imageRef: 'asset-31-page-4', defaultNextPageNumber: null },
  ],
  branches: [],
  checkResults: { structurePassed: true, safetyPassed: true, licensePassed: true },
}
const form = {
  ageBand: 'AGE_4_5',
  topic: '友谊',
  characters: ['小兔'],
  scene: '森林',
  branching: true,
}
const sourceSession = {
  childProfileId: 7,
  sourceType: 'ORIGINAL',
  readingSessionId: 55,
  storyVersionId: 30,
  mode: 'PARENT_CHILD',
  status: 'IN_PROGRESS',
  currentPage: 2,
  visitedPageNumbers: [1, 2],
  revision: 4,
}
let state
let actions

beforeEach(() => {
  vi.resetModules()
  vi.resetAllMocks()
  localStorage.clear()
  sessionStorage.clear()
  localStorage.setItem('zhiya.account', 'parent-a')
  auth.checkHealth.mockResolvedValue({})
  auth.currentIdentity.mockResolvedValue({ role: 'GUARDIAN', accountId: 1 })
  profiles.listProfiles.mockResolvedValue([{
    childProfileId: 7,
    nickname: '小芽',
    ageBand: 'AGE_4_5',
  }])
  books.listStorybooks.mockResolvedValue([])
  books.recommendStorybooks.mockResolvedValue([])
  reading.listReadingSessions.mockResolvedValue([])
  reading.getReadingSession.mockResolvedValue({ session: sourceSession, events: [], report: null })
  reading.createReadingSession.mockResolvedValue({
    readingSessionId: 77,
    storyVersionId: 32,
    mode: 'PARENT_CHILD',
    status: 'IN_PROGRESS',
    currentPage: 3,
    visitedPageNumbers: [1, 2, 3],
    revision: 1,
  })
  storyWorkshop.generateStory.mockResolvedValue(draft)
  adminApi.listAdminStoryVersions.mockResolvedValue({ items: [] })
  adminApi.listAdminKnowledge.mockResolvedValue({ items: [] })
})

afterEach(() => {
  vi.clearAllTimers()
})

async function open(path = 'workshop') {
  window.history.replaceState({}, '', `/#${path}`)
  const store = await import('./useZhiya')
  state = store.zhiya
  actions = store.zhiyaActions
  await actions.bootstrap()
  return store
}

describe('workshop state and API sequencing', () => {
  it('creates a new generation only after the guardian submits the selected conditions', async () => {
    await open()
    expect(storyWorkshop.generateStory).not.toHaveBeenCalled()

    expect(await actions.generateWorkshopDraft(form)).toBe(true)
    expect(storyWorkshop.generateStory).toHaveBeenCalledWith(expect.objectContaining({
      ageBand: 'AGE_4_5',
      topic: '友谊',
      characters: ['小兔'],
      scene: '森林',
      branching: true,
      clientRequestId: expect.stringMatching(/^story-/),
    }), expect.any(Function))
    expect(state.workshop.generationStatus).toBe('review')
    expect(state.workshop.draft).toEqual(draft)
    expect(state.workshop.pendingGeneration).toBeNull()
  })

  it('sends free creation without inserting the quick form defaults', async () => {
    await open()
    const creativeBrief = '  海獭把蓝纽扣送给小螃蟹  '
    expect(await actions.generateWorkshopDraft({ ...form, creationMode: 'FREE', creativeBrief, tone: '温暖', length: 'STANDARD' })).toBe(true)
    expect(storyWorkshop.generateStory).toHaveBeenCalledWith({
      ageBand: form.ageBand, creationMode: 'FREE', creativeBrief: creativeBrief.trim(), tone: '温暖', length: 'STANDARD',
      branching: true, clientRequestId: expect.stringMatching(/^story-/),
    }, expect.any(Function))
  })

  it('confirms an uncertain generation with the exact original payload and idempotency key', async () => {
    await open()
    storyWorkshop.generateStory
      .mockRejectedValueOnce(new ApiError('网络中断', { code: 'REQUEST_OUTCOME_UNKNOWN' }))
      .mockResolvedValueOnce(draft)

    expect(await actions.generateWorkshopDraft(form)).toBe(false)
    expect(state.workshop.generationStatus).toBe('unknown')
    const original = structuredClone(storyWorkshop.generateStory.mock.calls[0][0])

    expect(await actions.retryWorkshopGeneration()).toBe(true)
    expect(storyWorkshop.generateStory).toHaveBeenCalledTimes(2)
    expect(storyWorkshop.generateStory.mock.calls[1][0]).toEqual(original)
    expect(state.workshop.generationStatus).toBe('review')
  })

  it('keeps the active continuation editable after redrawing its draft', async () => {
    books.getStoryVersion.mockResolvedValue({ ...draft, status: 'APPROVED_PRIVATE' })
    await open('workshop/continue/55')
    const original = { ...draft, continuation: { sourceReadingSessionId: 55, sourceRevision: 4, resumePageNumber: 3 } }
    storyWorkshop.generateStory.mockResolvedValue(original)
    expect(await actions.generateWorkshopDraft(form)).toBe(true)
    const refreshed = { ...original, illustrationReviewToken: 'updated' }
    expect(actions.restoreWorkshopDraft(refreshed)).toBe(true)
    expect(state.workshop.draft).toEqual(refreshed)
    expect(actions.resetWorkshopDraft()).toBe(true)
    expect(state.workshop.draft).toBeNull()
    expect(state.workshop.continuation.session.readingSessionId).toBe(55)
    expect(await actions.generateWorkshopDraft(form)).toBe(true)
    expect(storyWorkshop.generateStory.mock.lastCall[0]).toMatchObject({ sourceReadingSessionId: 55, expectedRevision: 4 })
  })

  it.each([true, false])('resets a reopened continuation through its source session (readable: %s)', async (readable) => {
    await open()
    const restored = { ...draft, continuation: { sourceReadingSessionId: 55, sourceRevision: 2, resumePageNumber: 3 } }
    expect(actions.restoreWorkshopDraft(restored)).toBe(true)
    if (readable) books.getStoryVersion.mockResolvedValue({ ...draft, status: 'APPROVED_PRIVATE' })
    else reading.getReadingSession.mockRejectedValue(new ApiError('源会话不可用', { status: 404 }))
    expect(actions.resetWorkshopDraft()).toBe(true)
    expect(window.location.hash).toBe('#workshop/continue/55')
    await actions.syncRoute()
    expect(reading.getReadingSession).toHaveBeenCalledWith(55)
    expect(storyWorkshop.generateStory).not.toHaveBeenCalled()
    expect(await actions.generateWorkshopDraft(form)).toBe(readable)
    if (readable) {
      const [request] = storyWorkshop.generateStory.mock.calls[0]
      expect(request).toMatchObject({ sourceReadingSessionId: 55, expectedRevision: sourceSession.revision })
      expect(request).not.toHaveProperty('ageBand')
    } else {
      expect(state.workshop.continuationError).toBeTruthy()
      expect(storyWorkshop.generateStory).not.toHaveBeenCalled()
    }
  })

  it('approves a reopened draft and switches a continuation using its frozen revision', async () => {
    await open()
    const restored = { ...draft, continuation: { sourceReadingSessionId: 55, sourceRevision: 2, resumePageNumber: 3 } }
    expect(actions.restoreWorkshopDraft(restored)).toBe(true)
    expect(state.workshop.draft).toEqual(restored)
    storyWorkshop.approveStoryVersion.mockResolvedValue({ ...restored, status: 'APPROVED_PRIVATE' })
    expect(await actions.approveWorkshopDraft()).toBe(true)
    expect(await actions.switchWorkshopContinuation()).toBe(true)
    expect(reading.createReadingSession).toHaveBeenCalledWith(expect.objectContaining({
      storyVersionId: 31, childProfileId: 7, sourceReadingSessionId: 55, expectedRevision: 2,
    }))
    expect(storyWorkshop.generateStory).not.toHaveBeenCalled()
  })

  it('approves the reviewed version and exposes the approved private result', async () => {
    await open()
    storyWorkshop.approveStoryVersion.mockResolvedValue({
      ...draft,
      status: 'APPROVED_PRIVATE',
    })
    await actions.generateWorkshopDraft(form)

    const pages = draft.pages.map(page => page.pageNumber)
    expect(await actions.approveWorkshopDraft(pages)).toBe(true)
    expect(storyWorkshop.approveStoryVersion).toHaveBeenCalledWith(31, 1, undefined, pages)
    expect(state.workshop.generationStatus).toBe('approved')
    expect(state.workshop.approvedVersion.status).toBe('APPROVED_PRIVATE')
  })

  it('starts a fresh request only after the guardian closes a terminal unknown result', async () => {
    await open()
    storyWorkshop.generateStory.mockRejectedValueOnce(new ApiError('生成结果未知', {
      status: 504, code: 'REQUEST_OUTCOME_UNKNOWN',
    }))
    await actions.generateWorkshopDraft(form)
    expect(state.workshop.generationStatus).toBe('endedUnknown')
    expect(await actions.generateWorkshopDraft(form)).toBe(false)
    expect(storyWorkshop.generateStory).toHaveBeenCalledTimes(1)
    expect(actions.resetWorkshopDraft()).toBe(true)
    expect(await actions.generateWorkshopDraft(form)).toBe(true)
    const [first, second] = storyWorkshop.generateStory.mock.calls
    expect(first[0].clientRequestId).not.toBe(second[0].clientRequestId)
  })

  it('clears a failed continuation when opening the regular workshop', async () => {
    reading.getReadingSession.mockRejectedValueOnce(new Error('无法读取会话'))
    await open('workshop/continue/55')
    expect(state.workshop.continuationError).toBeTruthy()
    window.history.replaceState({}, '', '/#workshop')
    await actions.syncRoute()
    expect(state.workshop.continuationError).toBe('')
    expect(await actions.generateWorkshopDraft(form)).toBe(true)
    expect(storyWorkshop.generateStory.mock.calls[0][0]).not.toHaveProperty('sourceReadingSessionId')
  })

  it('discards an approval lookup that finishes after logout', async () => {
    await open()
    await actions.generateWorkshopDraft(form)
    storyWorkshop.approveStoryVersion.mockRejectedValueOnce(new ApiError('timeout', { status: 504 }))
    let finishLookup
    books.getStoryVersion.mockImplementationOnce(() => new Promise(resolve => { finishLookup = resolve }))
    const approving = actions.approveWorkshopDraft()
    await vi.waitFor(() => expect(finishLookup).toBeTypeOf('function'))
    await actions.signOut()
    finishLookup({ ...draft, status: 'APPROVED_PRIVATE' })
    expect(await approving).toBe(false)
    expect(state.workshop.draft).toBeNull()
    expect(state.workshop.approvedVersion).toBeNull()
  })

  it('reads the committed approval after the connection drops without repeating the write', async () => {
    await open()
    actions.restoreWorkshopDraft(draft)
    storyWorkshop.approveStoryVersion.mockRejectedValueOnce(new ApiError('连接中断', { code: 'REQUEST_OUTCOME_UNKNOWN' }))
    books.getStoryVersion.mockRejectedValueOnce(new ApiError('暂时无法查询'))
    expect(await actions.approveWorkshopDraft([1, 2, 3, 4])).toBe(false)
    expect(state.workshop.approvalNeedsRefresh).toBe(true)
    expect(await actions.approveWorkshopDraft([1, 2, 3, 4])).toBe(false)
    books.getStoryVersion.mockResolvedValueOnce({ ...draft, status: 'APPROVED_PRIVATE' })
    expect(await actions.refreshWorkshopApproval()).toBe(true)
    expect(state.workshop.approvedVersion.status).toBe('APPROVED_PRIVATE')
    expect(state.workshop.approvalNeedsRefresh).toBe(false)
    expect(storyWorkshop.approveStoryVersion).toHaveBeenCalledTimes(1)
    expect(storyWorkshop.getReviewDraft).not.toHaveBeenCalled()
  })

  it('keeps approval blocked until the revised pending draft is read successfully', async () => {
    await open()
    const old = { ...draft, illustrationReviewToken: 'a'.repeat(32) }
    const updated = { ...draft, illustrationReviewToken: 'b'.repeat(32) }
    actions.restoreWorkshopDraft(old)
    storyWorkshop.approveStoryVersion.mockRejectedValueOnce(new ApiError('插画已更新', { status: 409 }))
    books.getStoryVersion.mockRejectedValue(new ApiError('绘本不可用', { status: 404 }))
    expect(await actions.approveWorkshopDraft([1, 2, 3, 4])).toBe(false)
    storyWorkshop.getReviewDraft.mockRejectedValueOnce(new ApiError('暂时无法读取草稿', { status: 503 }))
    expect(await actions.refreshWorkshopApproval()).toBe(false)
    expect(state.workshop.approvalNeedsRefresh).toBe(true)
    expect(state.workshop.draft).toEqual(old)
    storyWorkshop.getReviewDraft.mockResolvedValueOnce(updated)
    expect(await actions.refreshWorkshopApproval()).toBe(true)
    expect(state.workshop.approvalNeedsRefresh).toBe(false)
    expect(state.workshop.draft).toEqual(updated)
    expect(state.workshop.generationError).toBe('')
    expect(storyWorkshop.approveStoryVersion).toHaveBeenCalledTimes(1)
  })

  it('discards a shelf refresh that finishes after logout', async () => {
    await open()
    await actions.generateWorkshopDraft(form)
    storyWorkshop.approveStoryVersion.mockResolvedValueOnce({ ...draft, status: 'APPROVED_PRIVATE' })
    await actions.approveWorkshopDraft()
    let finishCatalog
    books.listStorybooks.mockImplementationOnce(() => new Promise(resolve => { finishCatalog = resolve }))
    const opening = actions.openApprovedPrivateShelf()
    await vi.waitFor(() => expect(finishCatalog).toBeTypeOf('function'))
    await actions.signOut()
    finishCatalog([])
    expect(await opening).toBe(false)
    expect(state.books.some(book => book.id === 'version-' + draft.storyVersionId)).toBe(false)
    expect(window.location.hash).not.toBe('#library')
  })

  async function approveForWorkshop(continuation = null) {
    await actions.generateWorkshopDraft(form)
    storyWorkshop.approveStoryVersion.mockResolvedValueOnce({ ...draft, status: 'APPROVED_PRIVATE', continuation })
    expect(await actions.approveWorkshopDraft()).toBe(true)
  }

  it('keeps a failed private shelf read retryable, then selects the online book from its real page', async () => {
    await open()
    await approveForWorkshop()
    books.listStorybooks.mockRejectedValueOnce(new ApiError('书架读取失败', { status: 503 }))
    expect(await actions.openApprovedPrivateShelf()).toBe(false)
    expect(window.location.hash).toBe('#workshop')
    expect(state.workshop.shelfError).toContain('书架读取失败')
    expect(state.booksSource).toBe('preview')
    expect(state.books.every(book => book.source === 'preview')).toBe(true)

    books.listStorybooks.mockResolvedValueOnce(Array.from({ length: 30 }, (_, i) => ({
      ...draft, storyVersionId: i + 100, status: 'PUBLISHED',
    }))).mockResolvedValueOnce([{ ...draft, status: 'APPROVED_PRIVATE' }])
    expect(await actions.openApprovedPrivateShelf()).toBe(true)
    expect(state.selectedBookId).toBe('version-31')
    expect(state.books.every(book => book.source === 'api')).toBe(true)
    expect(window.location.hash).toBe('#library')
  })

  it('does not reinsert a cached approval when the server returns an empty shelf', async () => {
    await open()
    await approveForWorkshop()
    expect(await actions.openApprovedPrivateShelf()).toBe(false)
    expect(state.workshop.shelfError).toBeTruthy()
    expect(state.books.some(book => book.id === 'version-31')).toBe(false)
  })

  it.each(['success', 'stale'])('ignores a late %s switch after the guardian leaves', async outcome => {
    books.getStoryVersion.mockResolvedValue({ ...draft, storyVersionId: 30, status: 'APPROVED_PRIVATE' })
    await open('workshop/continue/55')
    await approveForWorkshop({ sourceReadingSessionId: 55, sourceRevision: 4, resumePageNumber: 3 })
    let resolveSwitch, rejectSwitch
    reading.createReadingSession.mockImplementationOnce(() => new Promise((resolve, reject) => {
      resolveSwitch = resolve
      rejectSwitch = reject
    }))
    const switching = actions.switchWorkshopContinuation()
    const destination = outcome === 'success' ? 'library' : 'workshop'
    actions.navigate(destination)
    await actions.syncRoute()
    if (outcome === 'stale') {
      storyWorkshop.generateStory.mockResolvedValueOnce({ ...draft, storyVersionId: 99 })
      expect(await actions.generateWorkshopDraft(form)).toBe(true)
      rejectSwitch(new ApiError('进度过期', { status: 409, code: 'CONTINUATION_STALE' }))
    } else {
      resolveSwitch({ readingSessionId: 77, currentPage: 3 })
    }
    expect(await switching).toBe(false)
    expect(window.location.hash).toBe('#' + destination)
    if (outcome === 'stale') {
      expect(state.workshop.draft.storyVersionId).toBe(99)
      expect(reading.getReadingSession).toHaveBeenCalledTimes(1)
    } else {
      expect(state.currentSession).toBeNull()
      expect(state.workshop.switchBusy).toBe(false)
      actions.navigate('workshop/continue/55')
      await actions.syncRoute()
      expect(await actions.switchWorkshopContinuation()).toBe(true)
      expect(reading.createReadingSession.mock.calls[1][0]).toEqual(reading.createReadingSession.mock.calls[0][0])
    }
  })

  it('ignores a stale-source refresh error after the guardian leaves the workshop', async () => {
    books.getStoryVersion.mockResolvedValue({ ...draft, status: 'APPROVED_PRIVATE' })
    await open('workshop/continue/55')
    await approveForWorkshop({ sourceReadingSessionId: 55, sourceRevision: 4, resumePageNumber: 3 })
    let rejectRefresh
    reading.createReadingSession.mockRejectedValueOnce(new ApiError('进度过期', { status: 409, code: 'CONTINUATION_STALE' }))
    reading.getReadingSession.mockImplementationOnce(() => new Promise((_, reject) => { rejectRefresh = reject }))
    const switching = actions.switchWorkshopContinuation()
    await vi.waitFor(() => expect(rejectRefresh).toBeTypeOf('function'))
    actions.navigate('library')
    await actions.syncRoute()
    const previousToast = state.toast.message
    rejectRefresh(new Error('旧会话读取失败'))
    expect(await switching).toBe(false)
    expect(state.toast.message).toBe(previousToast)
    expect(state.workshop.continuationError).toBe('')
    expect(state.workshop.continuationLoading).toBe(false)
  })

  it('reloads stale progress and waits for the guardian before generating again', async () => {
    books.getStoryVersion.mockResolvedValue({ ...draft, status: 'RETIRED' })
    await open('workshop/continue/55')
    reading.getReadingSession.mockResolvedValue({ session: {
      ...sourceSession, revision: 5, currentPage: 3, visitedPageNumbers: [1, 2, 3],
    } })
    storyWorkshop.generateStory.mockRejectedValueOnce(new ApiError('进度已更新', { status: 409, code: 'CONTINUATION_STALE' }))
    expect(await actions.generateWorkshopDraft(form)).toBe(false)
    expect(state.workshop.continuation.session.revision).toBe(5)
    expect(state.workshop.continuation.resumePageNumber).toBe(4)
    expect(storyWorkshop.generateStory).toHaveBeenCalledTimes(1)
    expect(await actions.generateWorkshopDraft(form)).toBe(true)
    const [first, second] = storyWorkshop.generateStory.mock.calls
    expect(second[0]).toMatchObject({ expectedRevision: 5, sourceReadingSessionId: 55 })
    expect(second[0].clientRequestId).not.toBe(first[0].clientRequestId)
  })

  it('rejects a retired public library version on the continuation route', async () => {
    reading.getReadingSession.mockResolvedValue({ session: { ...sourceSession, sourceType: 'LIBRARY' } })
    books.getStoryVersion.mockResolvedValue({ ...draft, status: 'RETIRED' })
    await open('workshop/continue/55')
    expect(state.workshop.continuation).toBeNull()
    expect(state.workshop.continuationError).toBeTruthy()
    expect(storyWorkshop.generateStory).not.toHaveBeenCalled()
  })

  it('continues from the frozen session revision and switches to the approved resume page', async () => {
    profiles.listProfiles.mockResolvedValue([
      { childProfileId: 8, nickname: '小松', ageBand: 'AGE_3_4' },
      { childProfileId: 7, nickname: '小芽', ageBand: 'AGE_4_5' },
    ])
    books.getStoryVersion.mockResolvedValue({
      ...draft,
      storyVersionId: 30,
      status: 'APPROVED_PRIVATE',
    })
    await open('workshop/continue/55')
    expect(state.activeProfileId).toBe(8)
    expect(state.workshop.continuation.session.revision).toBe(4)

    await actions.generateWorkshopDraft(form)
    const generation = storyWorkshop.generateStory.mock.calls[0][0]
    expect(generation).toMatchObject({
      sourceReadingSessionId: 55,
      expectedRevision: 4,
      topic: '友谊',
      branching: true,
    })
    expect(generation).not.toHaveProperty('ageBand')

    const approved = {
      ...draft,
      storyVersionId: 32,
      status: 'APPROVED_PRIVATE',
      continuation: {
        sourceReadingSessionId: 55,
        sourceRevision: 4,
        resumePageNumber: 3,
      },
    }
    storyWorkshop.approveStoryVersion.mockResolvedValue(approved)
    await actions.approveWorkshopDraft()
    expect(await actions.switchWorkshopContinuation()).toBe(true)
    expect(reading.createReadingSession).toHaveBeenCalledWith({
      childProfileId: 7,
      storyVersionId: 32,
      mode: 'PARENT_CHILD',
      sourceReadingSessionId: 55,
      expectedRevision: 4,
      clientRequestId: expect.stringMatching(/^switch-/),
    })
    expect(window.location.hash).toBe('#reader/77')
  })
})
