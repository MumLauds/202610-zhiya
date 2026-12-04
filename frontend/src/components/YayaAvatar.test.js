import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import YayaAvatar from './YayaAvatar.vue'

const { createYaya } = vi.hoisted(() => ({ createYaya: vi.fn() }))
vi.mock('./yayaScene', () => ({ createYaya }))

afterEach(() => {
  createYaya.mockReset()
  vi.unstubAllGlobals()
})

it('loads on intersection, waves on click, and disposes when leaving the reader', async () => {
  vi.stubGlobal('WebGL2RenderingContext', function () {})
  let notifyIntersection
  const disconnect = vi.fn()
  vi.stubGlobal('IntersectionObserver', class {
    constructor(callback) { notifyIntersection = callback }
    observe() {}
    disconnect = disconnect
  })
  const actor = { ready: () => true, wave: vi.fn(), dispose: vi.fn() }
  createYaya.mockResolvedValue(actor)
  const wrapper = mount(YayaAvatar, { props: { compact: true } })
  notifyIntersection([{ isIntersecting: false }])
  await flushPromises()
  expect(createYaya).not.toHaveBeenCalled()
  notifyIntersection([{ isIntersecting: true }])
  await flushPromises()
  await wrapper.get('button[data-yaya-render="3d"]').trigger('click')
  expect(actor.wave).toHaveBeenCalledOnce()
  wrapper.unmount()
  expect(disconnect).toHaveBeenCalled()
  expect(actor.dispose).toHaveBeenCalledOnce()
})

it('falls back when WebGL fails and disposes an old or late model exactly once', async () => {
  vi.stubGlobal('WebGL2RenderingContext', function () {})
  vi.stubGlobal('IntersectionObserver', undefined)
  const first = { ready: () => true, dispose: vi.fn() }
  const late = { ready: () => true, dispose: vi.fn() }
  let finishLoad, loseContext
  createYaya.mockRejectedValueOnce(new Error('WebGL unavailable'))
    .mockImplementationOnce(async (_host, _props, onLost) => {
      loseContext = onLost
      return first
    })
    .mockImplementationOnce(() => new Promise(resolve => { finishLoad = resolve }))
  const wrapper = mount(YayaAvatar)
  const render = () => wrapper.get('[data-yaya-render]').attributes('data-yaya-render')
  try {
    await flushPromises()
    expect(render()).toBe('2d')
    expect(wrapper.get('img').attributes('src')).toContain('yaya-reading-preview.webp')
    await wrapper.setProps({ enabled: false })
    await wrapper.setProps({ enabled: true })
    await flushPromises()
    expect(render()).toBe('3d')
    loseContext()
    await flushPromises()
    expect(render()).toBe('2d')
    await wrapper.setProps({ enabled: false })
    expect(first.dispose).toHaveBeenCalledOnce()
    await wrapper.setProps({ enabled: true })
    await flushPromises()
    await wrapper.setProps({ enabled: false })
    finishLoad(late)
    await flushPromises()
    expect(late.dispose).toHaveBeenCalledOnce()
    expect(render()).toBe('2d')
  } finally { wrapper.unmount() }
  expect(first.dispose).toHaveBeenCalledOnce()
  expect(late.dispose).toHaveBeenCalledOnce()
})
