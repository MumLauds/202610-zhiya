import { flushPromises, mount } from '@vue/test-utils'
import { expect, it, vi } from 'vitest'
import { defineComponent, effectScope, ref } from 'vue'
import ReaderConversation from './ReaderConversation.vue'
import { useConversationReplies } from '../composables/useConversationReplies'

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

it('ends audio waiting on a bounded timeout and discards requests when leaving the visit', async () => {
  vi.useFakeTimers()
  const scope = effectScope()
  const visit = ref(1)
  const request = vi.fn(() => new Promise(() => {}))
  const chat = scope.run(() => useConversationReplies(() => visit.value,
    { request, stopOther: vi.fn(), canPlay: () => true }))
  const event = { eventType: 'ASK', interactionEventId: 2, revision: 2, outputText: '听一听雨声。' }
  try {
    chat.settle(chat.begin([], 'ASK', 1), event)
    await vi.advanceTimersByTimeAsync(20_001)
    expect(chat.entries.get(2)).toMatchObject({ state: 'text_only', waiting: false })
    chat.settle(chat.begin([], 'ASK', 2), { ...event, interactionEventId: 3 })
    await vi.advanceTimersByTimeAsync(0)
    const signal = request.mock.calls.at(-1)[1]
    visit.value = 2
    expect(signal.aborted).toBe(true)
    expect(chat.entries.size).toBe(0)
    expect(chat.media.value).toBeNull()
  } finally {
    scope.stop()
    vi.useRealTimers()
  }
})

it('keeps one avatar and one row from text through playable audio, then replays only on request', async () => {
  let audio
  let releaseUrl
  const request = vi.fn(() => new Promise(resolve => { releaseUrl = resolve }))
  vi.stubGlobal('Audio', class extends EventTarget {
    readyState = 0
    duration = 4.2
    constructor() { super(); audio = this }
    play = vi.fn().mockResolvedValue(undefined)
    pause = vi.fn()
    removeAttribute = vi.fn()
  })
  const events = ref([])
  let chat
  const wrapper = mount(defineComponent({
    components: { ReaderConversation },
    setup() {
      chat = useConversationReplies(() => 'session:visit', { request, stopOther: vi.fn(), canPlay: () => true })
      return { chat, events }
    },
    template: '<ReaderConversation :events="events" :replies="chat" child-avatar="red-panda" voice-enabled />',
  }))
  try {
    const parts = [{ type: 'text', text: '像一把小伞！' }]
    const turn = chat.stage(parts)
    chat.begin(parts, 'ANSWER', 1)
    await flushPromises()
    const row = wrapper.findAll('.reader-message').at(-1).element
    const avatar = row.querySelector('img')
    expect(wrapper.get('.reader-child-avatar .profile-avatar-preset')).toBeDefined()
    const answer = {
      interactionEventId: 2, revision: 2, eventType: 'ANSWER', segments: parts,
      replyText: '它像一把小伞。', agentReceipt: { version: '2.0', action: 'RESPOND' },
    }
    events.value = [answer]
    await flushPromises()
    expect(wrapper.text()).not.toContain(answer.replyText)
    expect(wrapper.findAll('.reader-message')).toHaveLength(2)
    chat.settle(turn, answer, () => false)
    await flushPromises()
    expect(request).toHaveBeenCalledExactlyOnceWith({ interactionEventId: 2, readReply: true, replayEvent: true }, expect.any(AbortSignal))
    releaseUrl({ audioUrl: '/api/v1/media/fixture' })
    await flushPromises()
    audio.readyState = 1
    audio.dispatchEvent(new Event('loadedmetadata'))
    await flushPromises()
    expect(wrapper.find('.reader-waiting').exists()).toBe(true)
    expect(wrapper.text()).not.toContain(answer.replyText)
    audio.readyState = 3
    audio.dispatchEvent(new Event('canplay'))
    await flushPromises()
    expect(wrapper.find('.reader-waiting').exists()).toBe(false)
    expect(wrapper.findAll('.reader-message').at(-1).element).toBe(row)
    expect(row.querySelector('img')).toBe(avatar)
    expect(wrapper.text()).toContain(answer.replyText)
    expect(wrapper.get('.reader-voice-bar').text()).toContain('0:05')
    expect(audio.play).not.toHaveBeenCalled()
    await wrapper.get('.reader-voice-bar').trigger('click')
    await flushPromises()
    expect(audio.play).toHaveBeenCalledOnce()
    expect(request).toHaveBeenCalledOnce()
  } finally {
    wrapper.unmount()
    vi.unstubAllGlobals()
  }
})

it('retries only the saved audio, renews an expired URL, and pauses the previous reply', async () => {
  const nodes = []
  vi.stubGlobal('Audio', class extends EventTarget {
    readyState = 3
    duration = 2
    constructor() { super(); nodes.push(this) }
    play = vi.fn().mockResolvedValue(undefined)
    pause = vi.fn()
    removeAttribute = vi.fn()
  })
  const request = vi.fn().mockRejectedValueOnce(new Error('TTS unavailable'))
    .mockResolvedValueOnce({ audioUrl: '/expired.wav', expiresAt: '2000-01-01T00:00:00Z' })
    .mockResolvedValue({ audioUrl: '/reply.wav' })
  const stopOther = vi.fn()
  const scope = effectScope()
  const chat = scope.run(() => useConversationReplies(() => 'visit', { request, stopOther, canPlay: () => true }))
  const event = { eventType: 'ASK', interactionEventId: 2, revision: 2, outputText: '听一听雨声。' }
  const earlier = { ...event, interactionEventId: 1 }
  try {
    chat.settle(chat.begin([], 'ASK', 1), event, () => true)
    await flushPromises()
    expect(chat.entries.get(2)).toMatchObject({ state: 'text_only', waiting: false, event })
    await chat.play(event, { retry: true })
    expect(chat.entries.get(2).state).toBe('ready')
    expect(nodes[0].play).not.toHaveBeenCalled()
    await chat.play(event)
    expect(request.mock.calls.slice(0, 3).map(([source]) => source.interactionEventId)).toEqual([2, 2, 2])
    expect(nodes[1].play).toHaveBeenCalledOnce()
    await chat.play(earlier)
    expect(nodes[1].pause).toHaveBeenCalledOnce()
    expect(nodes[2].play).toHaveBeenCalledOnce()
    expect(stopOther).toHaveBeenCalled()
    chat.stop()
    expect(nodes[2].pause).toHaveBeenCalledOnce()
  } finally {
    scope.stop()
    vi.unstubAllGlobals()
  }
})
