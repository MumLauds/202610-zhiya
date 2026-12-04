import { afterEach, expect, it, vi } from 'vitest'
import { mount, type VueWrapper } from '@vue/test-utils'
import BookCarousel from './BookCarousel.vue'

let wrapper: VueWrapper
afterEach(() => { wrapper?.unmount(); vi.unstubAllGlobals() })

it('makes only visible covers interactive and updates as the selection changes', async () => {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  const books = Array.from({ length: 8 }, (_, i) => ({ id: String(i + 1), title: `绘本${i + 1}` }))
  wrapper = mount(BookCarousel, { props: { books, selectedId: '1' } })
  const covers = wrapper.findAll('.wheel-book')
  expect(covers.filter(cover => cover.attributes('inert') === undefined)).toHaveLength(5)
  expect(covers[3].attributes()).toHaveProperty('inert')
  expect(wrapper.findAll('.carousel-dot[inert]')).toHaveLength(0)

  await wrapper.setProps({ selectedId: '4' })
  expect(covers[0].attributes()).toHaveProperty('inert')
  expect(covers[3].attributes('inert')).toBeUndefined()
  expect(covers[3].attributes('aria-current')).toBe('true')
})

it('keeps the selected shelf dot visible after loading more books and wrapping to the first book', async () => {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  const books = Array.from({ length: 60 }, (_, i) => ({ id: String(i + 1), title: `绘本${i + 1}` }))
  wrapper = mount(BookCarousel, { props: { books: books.slice(0, 30), selectedId: '1' } })
  const strip = wrapper.get<HTMLElement>('.carousel-dots').element
  Object.defineProperty(strip, 'clientWidth', { value: 300 })
  await wrapper.setProps({ books })
  const dots = wrapper.findAll('.carousel-dot')
  dots.forEach((dot, index) => {
    Object.defineProperties(dot.element, {
      offsetLeft: { value: 9 + index * 25 },
      offsetWidth: { value: 22 },
    })
  })

  await wrapper.setProps({ selectedId: '60' })
  expect(strip.scrollLeft + strip.clientWidth).toBeGreaterThanOrEqual((dots[59].element as HTMLElement).offsetLeft + 22)
  await dots[59].trigger('click')
  expect(wrapper.emitted('select').at(-1)).toEqual(['60'])
  await wrapper.get('[aria-label="切换到下一本"]').trigger('click')
  expect(wrapper.emitted('select').at(-1)).toEqual(['1'])
  await wrapper.setProps({ selectedId: '1' })
  expect(strip.scrollLeft).toBeLessThanOrEqual((dots[0].element as HTMLElement).offsetLeft)
})

it('changes selection for horizontal touch and arrow keys while vertical scrolling does not select a book', async () => {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  const books = ['1', '2', '3'].map(id => ({ id, title: id }))
  wrapper = mount(BookCarousel, { props: { books, selectedId: '2' } })
  const wheel = wrapper.get('.book-wheel')
  await wheel.trigger('touchstart', { touches: [{ clientX: 110, clientY: 90 }] })
  await wheel.trigger('touchend', { changedTouches: [{ clientX: 95, clientY: 160 }] })
  expect(wrapper.emitted('select')).toBeUndefined()
  await wheel.trigger('touchstart', { touches: [{ clientX: 110, clientY: 90 }] })
  await wheel.trigger('touchend', { changedTouches: [{ clientX: 50, clientY: 92 }] })
  expect(wrapper.emitted('select')).toEqual([['3']])
  await wrapper.setProps({ selectedId: '3' })
  await wheel.get('[aria-current="true"]').trigger('keydown', { key: 'ArrowLeft' })
  expect(wrapper.emitted('select')).toEqual([['3'], ['2']])
  expect(wrapper.emitted('start')).toBeUndefined()
})

it('moves keyboard focus with the selected cover or dot, and lets a fresh tap open the book after a swipe', async () => {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  vi.stubGlobal('matchMedia', () => ({ matches: true }))
  const books = ['1', '2', '3'].map(id => ({ id, title: id }))
  wrapper = mount(BookCarousel, { attachTo: document.body, props: { books, selectedId: '1',
    onSelect: (id: string) => wrapper.setProps({ selectedId: id }) } })
  const wheel = wrapper.get('.book-wheel')
  for (const selector of ['.wheel-book', '.carousel-dot']) {
    const current = wrapper.get<HTMLButtonElement>(selector + '[aria-current="true"]')
    current.element.focus()
    await current.trigger('keydown', { key: 'ArrowRight' })
    expect(document.activeElement).toBe(wrapper.get(selector + '[aria-current="true"]').element)
  }
  await wheel.trigger('touchstart', { touches: [{ clientX: 100, clientY: 50 }] })
  await wheel.trigger('touchend', { changedTouches: [{ clientX: 30, clientY: 50 }] })
  const center = wheel.get('[aria-current="true"]')
  await center.trigger('click', { detail: 1 })
  expect(wrapper.emitted('start')).toBeUndefined()
  await center.trigger('touchstart', { touches: [{ clientX: 45, clientY: 50 }] })
  await center.trigger('touchend', { changedTouches: [{ clientX: 45, clientY: 50 }] })
  await center.trigger('click', { detail: 1 })
  expect(wrapper.emitted('start')).toEqual([[books[0]]])
})
