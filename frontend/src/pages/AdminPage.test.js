import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import * as adminApi from '../api/admin'
import AdminPage from './AdminPage.vue'
import AdminReadPanel from './admin/AdminReadPanel.vue'

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('copies sparse page numbers, default routes, terminal pages and branch choices into the next edition', async () => {
  const pages = [{ pageNumber: 1, text: '出发', defaultNextPageNumber: 5 },
    { pageNumber: 3, text: '支线结局', defaultNextPageNumber: null },
    { pageNumber: 5, text: '主线结局', defaultNextPageNumber: null }]
  const branch = { fromPageNumber: 1, nextPageNumber: 3, choiceLabel: '过桥，等一等' }
  const story = { storybookId: 7, storyVersionId: 12, title: '小桥', status: 'PUBLISHED',
    topics: ['观察'], licenseNote: '原创', pages, branches: [branch], versions: [],
    editionReview: { previousVersionId: 11, qualityGrade: 'A', workStage: 'REVIEW', reviewNotes: '图文复核完成' } }
  vi.spyOn(adminApi, 'readAdmin').mockResolvedValue(story)
  const createStoryAction = vi.fn().mockResolvedValue(true)
  const view = mount(AdminPage, { props: { admin: { storyVersions: [story] }, createStoryAction,
    createKnowledgeAction: vi.fn(), updateKnowledgeAction: vi.fn(), setStoryStatusAction: vi.fn() } })
  await view.get('tbody button').trigger('click')
  await flushPromises()
  expect(view.get('[role="dialog"]').text()).toContain('A · 已上线')
  expect(view.get('[role="dialog"]').text()).toContain('图文复核完成')
  await view.get('[role="dialog"] button.primary').trigger('click')
  await view.get('.admin-form').trigger('submit')
  expect(createStoryAction).toHaveBeenCalledWith(expect.objectContaining({
    storybookId: 7, pages: pages.map(page => ({ ...page, imageRef: 'none' })), branches: [branch],
  }))
  view.unmount()
})

it.each([['11-1', '11-1'], ['11-bad', '—']])('displays the deployment receipt run %s', async (run, expected) => {
  vi.spyOn(adminApi, 'readAdmin').mockImplementation(async path => path === 'system/receipts'
    ? { deployments: { status: 'NOT_CONNECTED', items: [] }, backups: { status: 'NOT_CONNECTED', items: [] } }
    : { services: [] })
  vi.stubGlobal('fetch', vi.fn(async url => url === '/_deployment/current.json'
    ? Response.json({ revision: 'a'.repeat(40), run })
    : new Response(null, { headers: { 'content-type': 'image/webp' } })))
  const view = mount(AdminReadPanel, { props: { section: 'system' } })
  await view.findAll('button').find(button => button.text() === '部署与备份回执').trigger('click')
  await flushPromises()
  expect(view.findAll('dd').map(cell => cell.text())).toEqual(['a'.repeat(40), '—', expected])
  view.unmount()
})

it('sends one paid illustration probe only after the administrator confirms', async () => {
  vi.spyOn(adminApi, 'readAdmin').mockResolvedValue({ services: [
    { type: 'IMAGE', name: 'AI 插画', configured: true, availability: 'CONFIGURED' },
  ] })
  const probe = vi.spyOn(adminApi, 'probeIllustration').mockResolvedValue({ data: { status: 'AVAILABLE' } })
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
  const view = mount(AdminReadPanel, { props: { section: 'agent' } })
  await flushPromises()
  const button = view.findAll('button').find(item => item.text() === '探测一张图片')
  await button.trigger('click')
  expect(probe).not.toHaveBeenCalled()
  confirm.mockReturnValue(true)
  await button.trigger('click')
  await flushPromises()
  expect(probe).toHaveBeenCalledTimes(1)
  expect(view.get('[role="status"]').text()).toBe('检查通过')
  view.unmount()
})

it('shows the draft preview and withdraws the selected retired edition', async () => {
  const draft = { storyVersionId: 2, storybookId: 1, versionNumber: 2, status: 'DRAFT',
    title: '纸船', pages: [{ pageNumber: 1, text: '小船', imageRef: 'asset-2-page-1' }] }
  const retired = { ...draft, storyVersionId: 1, versionNumber: 1, status: 'RETIRED', pages: [] }
  const setStoryStatusAction = vi.fn().mockResolvedValue(true)
  const view = mount(AdminPage, { props: { admin: { storyVersions: [draft, retired] },
    createStoryAction: vi.fn(), createKnowledgeAction: vi.fn(), updateKnowledgeAction: vi.fn(), setStoryStatusAction } })
  const rows = view.findAll('tbody tr')
  expect(rows[0].get('img').attributes('src')).toBe('/api/v1/media/asset-2-page-1')
  await rows[1].get('button.danger').trigger('click')
  expect(setStoryStatusAction).not.toHaveBeenCalled()
  await view.get('[role="dialog"] .primary').trigger('click')
  expect(setStoryStatusAction).toHaveBeenCalledWith(1, 'WITHDRAWN')
  view.unmount()
})

it('creates a team upgrade, saves its review and confirms rollback through the admin HTTP client', async () => {
  const current = { storybookId: 7, storyVersionId: 22, versionNumber: 2, title: '猫咪和蝴蝶',
    status: 'PUBLISHED', isTeamOriginal: true, upgradeCoverRef: 'v2/cover.png', coverRef: 'asset-22-cover',
    ageBand: 'AGE_3_4', topics: ['观察'], licenseNote: '课程授权', versions: [], branches: [],
    pages: [{ pageNumber: 1, text: '小猫望向窗外。\n---\n蝴蝶停在窗台。', sourceImageRef: 'v2/P1.png', imageRef: 'asset-22-page-1', defaultNextPageNumber: 3 },
      { pageNumber: 3, text: '再见，蝴蝶！', sourceImageRef: 'v2/P3.png', defaultNextPageNumber: null }] }
  const previous = { ...current, versionNumber: 1, storyVersionId: 7, status: 'RETIRED' }
  let savedReview = { qualityGrade: 'B', workStage: 'ART', reviewNotes: '复核中', previousVersionId: 7 }
  const writes = []
  const historyRows = Array.from({ length: 49 }, (_, n) => ({ ...current, storyVersionId: 50 + n, status: 'DRAFT', versionNumber: n + 3 }))
  const reply = data => new Response(JSON.stringify({ data }), { headers: { 'Content-Type': 'application/json' } })
  document.cookie = 'zhiya_csrf=editor-test; path=/'
  const fetch = vi.fn(async (url, options) => {
    const path = new URL(url, 'https://test.local')
    if (options.method !== 'GET') {
      const body = JSON.parse(options.body)
      expect(options.headers.get('X-CSRF-Token')).toBe('editor-test')
      expect(options.headers.get('Idempotency-Key')).toBeTruthy()
      writes.push([options.method, path.pathname, body])
      if (options.method === 'PUT') savedReview = { ...savedReview, ...body }
      return reply({ storyVersionId: 22 })
    }
    if (path.pathname.endsWith('/original-editions')) {
      expect(path.searchParams.get('storybookId')).toBe('7')
      return reply({ items: path.searchParams.get('page') === '1' ? [...historyRows, { ...current, ...savedReview }] : [previous] })
    }
    const version = path.pathname.endsWith('/22') ? current : previous
    return reply({ ...version, editionReview: version === current ? savedReview : null })
  })
  vi.stubGlobal('fetch', fetch)
  const view = mount(AdminPage, { props: { admin: { storyVersions: [current] },
    createStoryAction: adminApi.createAdminStory, setStoryStatusAction: adminApi.updateAdminStoryStatus,
    createKnowledgeAction: vi.fn(), updateKnowledgeAction: vi.fn() } })
  try {
    await view.get('tbody button').trigger('click')
    await flushPromises()
    expect(view.get('.edition-history').text()).toContain('已归档')
    await view.get('.edition-review select').setValue('A')
    await view.findAll('.edition-review select')[1].setValue('REVIEW')
    await view.get('.edition-review textarea').setValue('五页正文和插画已核对')
    await view.get('.edition-review').trigger('submit')
    await flushPromises()
    expect(writes[0]).toEqual(['PUT','/api/v1/admin/original-editions/22/review',
      { qualityGrade: 'A', workStage: 'REVIEW', reviewNotes: '五页正文和插画已核对' }])
    expect(view.get('.edition-history').text()).toContain('五页正文和插画已核对')
    await view.findAll('button').find(b => b.text() === '以此版本创建草稿').trigger('click')
    expect(view.get('.admin-form').text()).toContain('v2（#22）')
    await view.get('.admin-form').trigger('submit')
    await flushPromises()
    expect(writes[1]).toEqual(['POST','/api/v1/admin/storybooks',expect.objectContaining({
      storybookId: 7, upgrade: { previousVersionId: 22, coverRef: 'v2/cover.png' },
      pages: current.pages.map(({ pageNumber, text, sourceImageRef, defaultNextPageNumber }) => ({
        pageNumber, text, imageRef: sourceImageRef, defaultNextPageNumber,
      })),
    })])
    await view.get('tbody button').trigger('click')
    await flushPromises()
    await view.findAll('.edition-history button').at(-1).trigger('click')
    await flushPromises()
    await view.findAll('button').find(b => b.text() === '回切到此版本').trigger('click')
    expect(view.get('[role="dialog"]').text()).toContain('v2（#22）切换为 v1（#7）')
    expect(writes).toHaveLength(2)
    await view.get('[role="dialog"] button.primary').trigger('click')
    await flushPromises()
    expect(writes[2]).toEqual(['PATCH','/api/v1/admin/story-versions/7',{ status: 'PUBLISHED', expectedCurrentVersionId: 22 }])
  } finally {
    view.unmount()
  }
})

it('keeps an upgrade readable on history failure and only confirms a loaded illustration after retry', async () => {
  const review = { qualityGrade: 'A', workStage: 'REVIEW', reviewNotes: '核对完整', previousVersionId: 7 }
  const draft = { storybookId: 7, storyVersionId: 8, versionNumber: 2, title: '小桥', status: 'DRAFT',
    isTeamOriginal: true, topics: ['观察'], editionReview: review, branches: [],
    pages: [{ pageNumber: 1, text: '小桥下有一条河。', imageRef: 'asset-8-page-1' }] }
  const history = [{ ...draft, ...review }, { storyVersionId: 7, versionNumber: 1, status: 'PUBLISHED' }]
  let available = false
  vi.spyOn(adminApi, 'readAdmin').mockImplementation(async path => {
    if (path !== 'original-editions') return draft
    if (!available) throw new Error('暂时无法获取历史')
    return { items: history }
  })
  const view = mount(AdminPage, { props: { admin: { storyVersions: [draft] },
    createStoryAction: vi.fn(), setStoryStatusAction: vi.fn(), createKnowledgeAction: vi.fn(), updateKnowledgeAction: vi.fn() } })
  try {
    await view.get('tbody button').trigger('click')
    await flushPromises()
    expect(view.get('[role="dialog"]').text()).toContain(draft.pages[0].text)
    expect(view.find('.edition-review').exists()).toBe(false)
    available = true
    await view.get('[role="alert"] button').trigger('click')
    await flushPromises()
    const checkbox = view.get('.edition-page-review input')
    const publish = () => view.findAll('button').find(b => b.text() === '审核并发布新版')
    expect(checkbox.element.disabled).toBe(true)
    await view.get('.admin-pages img').trigger('load')
    await checkbox.setValue(true)
    expect(publish().element.disabled).toBe(false)
    await view.get('.admin-pages img').trigger('error')
    expect(checkbox.element.checked).toBe(false)
    expect(publish().element.disabled).toBe(true)
  } finally {
    view.unmount()
  }
})

it('requires the archived upgrade to have a saved A review before offering rollback', async () => {
  const assessment = { previousVersionId: 7, qualityGrade: 'B', workStage: 'REVIEW', reviewNotes: '复核画面' }
  const retired = { storybookId: 7, storyVersionId: 8, versionNumber: 2, status: 'RETIRED', isTeamOriginal: true,
    title: '小桥', topics: ['观察'], pages: [], branches: [], editionReview: assessment }
  vi.spyOn(adminApi, 'readAdmin').mockImplementation(async path => path === 'original-editions'
    ? { items: [{ ...retired, ...assessment }, { storyVersionId: 9, versionNumber: 3, status: 'PUBLISHED' }] } : retired)
  vi.spyOn(adminApi, 'saveEditionReview').mockImplementation(async (_, review) => Object.assign(assessment, review))
  const view = mount(AdminPage, { props: { admin: { storyVersions: [retired] },
    createStoryAction: vi.fn(), setStoryStatusAction: vi.fn(), createKnowledgeAction: vi.fn(), updateKnowledgeAction: vi.fn() } })
  try {
    await view.get('tbody button').trigger('click')
    await flushPromises()
    const rollback = () => view.findAll('button').find(b => b.text() === '回切到此版本')
    expect(rollback().element.disabled).toBe(true)
    await view.get('.edition-review select').setValue('A')
    expect(rollback().element.disabled).toBe(true)
    await view.get('.edition-review').trigger('submit')
    await flushPromises()
    expect(rollback().element.disabled).toBe(false)
  } finally {
    view.unmount()
  }
})

it('restores a reviewed legacy edition only after confirming that there is no published version', async () => {
  const review = { qualityGrade: 'A', workStage: 'REVIEW', reviewNotes: '已复核', previousVersionId: null }
  const archived = { storybookId: 7, storyVersionId: 8, versionNumber: 2, status: 'RETIRED', isTeamOriginal: true,
    isLegacyPublishedEdition: true, title: '小桥', pages: [], topics: [], branches: [], editionReview: review }
  vi.spyOn(adminApi, 'readAdmin').mockImplementation(async path => path === 'original-editions'
    ? { items: [{ ...archived, ...review }] } : archived)
  const setStoryStatusAction = vi.fn().mockResolvedValue(true)
  const view = mount(AdminPage, { props: { admin: { storyVersions: [archived] }, setStoryStatusAction,
    createStoryAction: vi.fn(), createKnowledgeAction: vi.fn(), updateKnowledgeAction: vi.fn() } })
  try {
    await view.get('tbody button').trigger('click')
    await flushPromises()
    await view.findAll('button').find(b => b.text() === '恢复上架此版本').trigger('click')
    expect(view.get('[role="dialog"]').text()).toContain('当前没有发布版')
    expect(setStoryStatusAction).not.toHaveBeenCalled()
    await view.get('[role="dialog"] button.primary').trigger('click')
    expect(setStoryStatusAction).toHaveBeenCalledWith(8, 'PUBLISHED', { expectedCurrentVersionId: null })
  } finally { view.unmount() }
})

it('creates a separate recovery draft from a withdrawn book and publishes with an explicit empty baseline', async () => {
  const old = { storybookId: 7, storyVersionId: 8, versionNumber: 1, status: 'WITHDRAWN', isTeamOriginal: true,
    reviewedAt: 1, title: '小桥', topics: ['观察'], licenseNote: '原创', branches: [],
    upgradeCoverRef: 'cover.png', pages: [{ pageNumber: 1, text: '小桥', sourceImageRef: 'page.png' }] }
  const review = { previousVersionId: 8, qualityGrade: 'A', workStage: 'REVIEW', reviewNotes: '已核对' }
  const draft = { ...old, storyVersionId: 9, versionNumber: 2, status: 'DRAFT', isRecoveryDraft: true, editionReview: review,
    pages: [{ ...old.pages[0], imageRef: 'asset-9-page-1' }] }
  vi.spyOn(adminApi, 'readAdmin').mockImplementation(async path => path === 'original-editions'
    ? { items: [old, { ...draft, ...review }] } : path.endsWith('/8') ? old : draft)
  const createStoryAction = vi.fn().mockResolvedValue(true)
  const setStoryStatusAction = vi.fn().mockResolvedValue(true)
  const view = mount(AdminPage, { props: { admin: { storyVersions: [old, draft] }, createStoryAction, setStoryStatusAction,
    createKnowledgeAction: vi.fn(), updateKnowledgeAction: vi.fn() } })
  try {
    await view.get('tbody button').trigger('click')
    await flushPromises()
    await view.findAll('button').find(b => b.text() === '创建恢复草稿').trigger('click')
    await view.get('.admin-form').trigger('submit')
    expect(createStoryAction).toHaveBeenCalledWith(expect.objectContaining({
      upgrade: { previousVersionId: 8, coverRef: 'cover.png', expectedCurrentVersionId: null },
    }))
    await flushPromises()
    await view.findAll('tbody tr')[1].get('button').trigger('click')
    await flushPromises()
    await view.get('.admin-pages img').trigger('load')
    await view.get('.edition-page-review input').setValue(true)
    await view.findAll('button').find(b => b.text() === '审核并发布新版').trigger('click')
    await view.get('[role="dialog"] button.primary').trigger('click')
    expect(setStoryStatusAction).toHaveBeenCalledWith(9, 'PUBLISHED', { expectedCurrentVersionId: null, reviewedPageNumbers: [1] })
  } finally { view.unmount() }
})
