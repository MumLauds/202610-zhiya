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
  const branch = { fromPageNumber: 1, nextPageNumber: 3, choiceLabel: '过桥' }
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
