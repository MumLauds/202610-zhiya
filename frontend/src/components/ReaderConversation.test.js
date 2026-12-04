import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import { effectScope, ref } from 'vue'
import ReaderConversation from './ReaderConversation.vue'
import { useConversationReplies } from '../composables/useConversationReplies'
import { expressions } from '../data/yayaExpressions'

it('keeps the history position while reading up and follows new turns at the bottom', async () => {
  const question = { interactionEventId: 1, eventType: 'QUESTION', outputText: '你注意到了什么？' }
  const answer = { interactionEventId: 2, eventType: 'ANSWER', inputText: '有一把伞。', replyText: '那把伞挡住了雨。' }
  const ask = { interactionEventId: 3, eventType: 'ASK', inputText: '谁撑着伞？', outputText: '小狐狸撑着伞。' }
  const wrapper = mount(ReaderConversation, { props: { events: [question], visitKey: 1 } })
  const log = wrapper.get('[role="log"]').element
  const positions = { height: 480, viewport: 120 }
  Object.defineProperties(log, {
    scrollHeight: { get: () => positions.height },
    clientHeight: { get: () => positions.viewport },
  })
  log.scrollTop = 96
  await wrapper.get('[role=log]').trigger('scroll')
  await wrapper.setProps({ events: [question, answer] })
  await flushPromises()
  expect(log.scrollTop).toBe(96)

  log.scrollTop = 360
  await wrapper.get('[role=log]').trigger('scroll')
  await wrapper.setProps({ events: [question, answer, ask] })
  positions.height = 600
  await flushPromises()
  expect(log.scrollTop).toBeGreaterThan(360)
  expect(wrapper.findAll('li .reader-message-avatar')).toHaveLength(5)
  expect(wrapper.findAll('li p').map((bubble) => bubble.text())).toEqual([
    question.outputText, answer.inputText, answer.replyText, ask.inputText, ask.outputText,
  ])

  await wrapper.setProps({ events: [], visitKey: 2 })
  expect(wrapper.findAll('li')).toHaveLength(0)
  wrapper.unmount()
})

it.each(['visit', 'session', 'profile'])('clears settled replies and rejects stale turns after a %s change', (changed) => {
  const scope = effectScope()
  const reading = ref({ visit: 1, session: 1, profile: 1 })
  const chat = scope.run(() => useConversationReplies(() => Object.values(reading.value).join(':')))
  try {
    const event = { eventType: 'ASK', interactionEventId: 2, outputText: '听一听雨声。', emotion: 'curious' }
    chat.settle(chat.begin([], 'ASK', 1), event)
    expect(chat.entries.get(2)).toMatchObject({ state: 'ready', fresh: true })
    const pending = chat.begin([], 'ASK', 2)
    reading.value[changed] = 2
    chat.settle(pending, { ...event, interactionEventId: 3 })
    expect(chat.entries.size).toBe(0)
    expect(chat.turn.value).toBeNull()
  } finally { scope.stop() }
})

it('keeps a device question separate from the pending web turn', async () => {
  const scope = effectScope()
  const chat = scope.run(() => useConversationReplies(() => 'visit'))
  const device = { eventType: 'ASK', interactionEventId: 2, revision: 2, source: 'DEVICE',
    inputText: '这是哪里？', outputText: '这是一片森林。' }
  const web = { eventType: 'ASK', interactionEventId: 3, revision: 3, outputText: '雨滴落到叶子上。' }
  chat.begin([{ type: 'text', text: '雨滴落在哪儿？' }], 'ASK', 1)
  const wrapper = mount(ReaderConversation, { props: { events: [device], replies: chat } })
  try {
    expect([web, device].findLast(chat.expectedEvent)).toBe(web)
    const row = wrapper.get('.reader-message-device')
    expect(row.get('.reader-speaker').text()).toBe('设备')
    expect(row.get('p').text()).toContain(device.inputText)
    expect(row.get('p').text()).toContain(device.outputText)
    expect(row.find('button').exists()).toBe(false)
    expect(wrapper.findAll('.reader-waiting')).toHaveLength(1)
  } finally {
    wrapper.unmount()
    scope.stop()
  }
})

it('maps all reply emotions independently and falls back for missing metadata and artwork', async () => {
  const keys = [...Object.keys(expressions), 'invalid', undefined]
  const events = keys.map((emotion, index) => ({
    eventType: 'QUESTION', interactionEventId: index + 1, outputText: '看看这页的画。', emotion,
  }))
  const wrapper = mount(ReaderConversation, { props: { events } })
  const images = wrapper.findAll('.reader-yaya-avatar')
  expect(images.map(image => image.attributes('data-emotion'))).toEqual([...Object.keys(expressions), 'neutral', 'neutral'])
  expect(new Set(images.slice(0, 8).map(image => image.attributes('src'))).size).toBe(8)
  const curious = images[2]
  await curious.trigger('error')
  expect(curious.attributes('src')).toBe(expressions.neutral.url)
  expect(curious.attributes('data-emotion')).toBe('curious')
  expect(images[1].attributes('src')).toBe(expressions.happy.url)
  wrapper.unmount()
})
