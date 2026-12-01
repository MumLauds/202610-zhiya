import { flushPromises, mount } from '@vue/test-utils'
import { expect, it } from 'vitest'
import ReaderConversation from './ReaderConversation.vue'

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
  await wrapper.setProps({ events: [question, answer] })
  await flushPromises()
  expect(log.scrollTop).toBe(96)

  log.scrollTop = 360
  await wrapper.setProps({ events: [question, answer, ask] })
  positions.height = 600
  await flushPromises()
  expect(log.scrollTop).toBeGreaterThan(360)
  expect(wrapper.findAll('li img')).toHaveLength(0)
  expect(wrapper.findAll('li > p').map((bubble) => bubble.text())).toEqual([
    question.outputText, answer.inputText, answer.replyText, ask.inputText, ask.outputText,
  ])

  await wrapper.setProps({ events: [], visitKey: 2 })
  expect(wrapper.findAll('li')).toHaveLength(0)
  wrapper.unmount()
})
