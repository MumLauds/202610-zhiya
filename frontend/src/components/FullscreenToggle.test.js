import { afterEach, describe, expect, it, vi } from 'vitest'
import { mount, flushPromises } from '@vue/test-utils'
import { h, ref } from 'vue'
import AppHeader from './AppHeader.vue'
import FullscreenToggle from './FullscreenToggle.vue'
import { provideFullscreen } from '../composables/useFullscreen'
import { provideOnboarding } from '../composables/useOnboarding'

const root = document.documentElement
const wrappers = []
const restore = []

function mockProperty(target, name, descriptor) {
  const previous = Object.getOwnPropertyDescriptor(target, name)
  Object.defineProperty(target, name, { configurable: true, ...descriptor })
  restore.push(() => {
    if (previous) Object.defineProperty(target, name, previous)
    else delete target[name]
  })
}

function browser({ supported = true, rejects = false } = {}) {
  let element = null
  function change(next) {
    element = next
    document.dispatchEvent(new Event('fullscreenchange'))
  }
  const enter = vi.fn(async () => {
    if (rejects) throw new DOMException('denied', 'NotAllowedError')
    change(root)
  })
  const exit = vi.fn(async () => change(null))
  mockProperty(document, 'fullscreenElement', { get: () => element })
  mockProperty(document, 'fullscreenEnabled', { value: supported })
  mockProperty(root, 'requestFullscreen', { value: supported ? enter : undefined })
  mockProperty(document, 'exitFullscreen', { value: supported ? exit : undefined })
  return { enter, exit, change }
}

function render(role = 'GUARDIAN') {
  const page = ref('home')
  const guideOpen = vi.fn()
  const wrapper = mount({
    setup() {
      provideFullscreen()
      const guide = provideOnboarding({
        accountId: role === 'GUARDIAN' ? 916 : null,
        profileId: null, profiles: [], profilesReady: true, page, navigate: guideOpen,
      })
      return () => h('div', [
        h(AppHeader, { key: page.value, route: { name: page.value }, auth: { authenticated: true, role } }),
        h('input', { name: 'draft' }),
        h('output', guide.overlay.value || ''),
      ])
    },
  }, { attachTo: document.body })
  wrappers.push(wrapper)
  return { wrapper, page, guideOpen }
}

afterEach(() => {
  wrappers.splice(0).forEach(wrapper => wrapper.unmount())
  restore.splice(0).reverse().forEach(fn => fn())
})

describe('global fullscreen', () => {
  it('keeps fullscreen across route changes and exits by button or browser event', async () => {
    const api = browser()
    const { wrapper, page } = render()
    const entry = wrapper.get('[aria-label="进入全屏"]')
    await wrapper.get('input').setValue('绘本草稿')
    expect(api.enter).not.toHaveBeenCalled()
    await entry.trigger('click')
    await flushPromises()
    expect(api.enter).toHaveBeenCalledOnce()
    expect(root.dataset.zhiyaFullscreen).toBe('native')
    expect(wrapper.get('nav').exists()).toBe(true)
    page.value = 'library'
    await flushPromises()
    expect(wrapper.get('input').element.value).toBe('绘本草稿')
    expect(wrapper.get('[aria-label="退出全屏"]').attributes('aria-pressed')).toBe('true')
    await wrapper.get('[aria-label="退出全屏"]').trigger('click')
    await flushPromises()
    expect(api.exit).toHaveBeenCalledOnce()
    api.change(root)
    await flushPromises()
    api.change(null)
    await flushPromises()
    expect(wrapper.get('[aria-label="进入全屏"]').attributes('aria-pressed')).toBe('false')
  })

  it('opens the guide separately while fullscreen remains active', async () => {
    browser()
    const { wrapper, page, guideOpen } = render()
    expect(wrapper.get('.header-family').findAll('button').map(button => button.attributes('aria-label')))
      .toEqual(['使用指南', '进入全屏', '打开账号'])
    await wrapper.get('[aria-label="进入全屏"]').trigger('click')
    await wrapper.get('[aria-label="使用指南"]').trigger('click')
    expect(wrapper.get('output').text()).toBe('guide')
    expect(page.value).toBe('home')
    expect(guideOpen).not.toHaveBeenCalled()
    expect(root.dataset.zhiyaFullscreen).toBe('native')
  })

  it.each([{ supported: false }, { rejects: true }])('falls back to a clearly labelled viewport mode for %o', async (options) => {
    browser(options)
    const { wrapper } = render()
    await wrapper.get('[aria-label="进入全屏"]').trigger('click')
    await flushPromises()
    expect(document.fullscreenElement).toBeNull()
    expect(root.dataset.zhiyaFullscreen).toBe('viewport')
    expect(wrapper.get('[aria-label="退出视口模式"]').exists()).toBe(true)
    expect(document.querySelector('.fullscreen-notice').textContent).toContain('视口模式')
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await flushPromises()
    expect(wrapper.get('[aria-label="进入全屏"]').exists()).toBe(true)
    expect(root.dataset.zhiyaFullscreen).toBeUndefined()
  })

  it('clears viewport layout and listeners when the enclosing app unmounts', async () => {
    const api = browser({ supported: false })
    const wrapper = mount({ setup() { provideFullscreen(); return () => h(FullscreenToggle) } })
    await wrapper.get('button').trigger('click')
    expect(root.dataset.zhiyaFullscreen).toBe('viewport')
    wrapper.unmount()
    expect(root.dataset.zhiyaFullscreen).toBeUndefined()
    api.change(root)
    expect(root.dataset.zhiyaFullscreen).toBeUndefined()
  })
})
