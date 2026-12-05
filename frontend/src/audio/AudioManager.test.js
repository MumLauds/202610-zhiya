import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, nextTick, ref, shallowRef } from 'vue'
import { afterEach, expect, it, vi } from 'vitest'
import { useReaderAudio } from './AudioManager'

function reply() {
  return Object.assign(new EventTarget(), { paused: false, ended: false, muted: false, volume: 1, readyState: 4 })
}

it('tracks the current voice only and applies independent gain and master mute', async () => {
  localStorage.removeItem('zhiya.reader.sound')
  const voice = shallowRef(null)
  const narration = shallowRef(null)
  let sound
  const wrapper = mount(defineComponent({
    setup() {
      sound = useReaderAudio({ active: false, page: '1:1', recording: false, voice, narration })
      return () => null
    },
  }))
  try {
    const first = reply(), second = reply()
    voice.value = first
    expect(sound.speaking.value).toBe(true)
    voice.value = second
    first.dispatchEvent(new Event('ended'))
    expect(sound.speaking.value).toBe(true)
    second.dispatchEvent(new Event('waiting'))
    expect(sound.speaking.value).toBe(false)
    second.dispatchEvent(new Event('playing'))
    expect(sound.speaking.value).toBe(true)
    second.dispatchEvent(new Event('pause'))
    expect(sound.speaking.value).toBe(false)
    narration.value = reply()
    sound.settings.yayaVoice = .4
    sound.settings.narration = .7
    await nextTick()
    expect(second.volume).toBe(.4)
    expect(narration.value.volume).toBe(.7)
    sound.settings.muted = true
    await nextTick()
    expect([second.muted, narration.value.muted]).toEqual([true, true])
    expect(JSON.parse(localStorage.getItem('zhiya.reader.sound'))).toMatchObject({ muted: true, yayaVoice: .4, narration: .7 })
    sound.settings.muted = false
    await nextTick()
    expect([second.volume, narration.value.volume]).toEqual([.4, .7])
  } finally {
    wrapper.unmount()
    localStorage.removeItem('zhiya.reader.sound')
  }
})

function audioNode() {
  return { connect: vi.fn(), disconnect: vi.fn() }
}

class FakeAudioContext extends EventTarget {
  static instances = []
  state = 'suspended'
  currentTime = 1
  destination = audioNode()
  gains = []
  sources = []
  elements = []
  resume = vi.fn(async () => {
    this.state = 'running'
    this.dispatchEvent(new Event('statechange'))
  })
  close = vi.fn(async () => { this.state = 'closed' })

  constructor() {
    super()
    FakeAudioContext.instances.push(this)
  }

  createGain() {
    const gain = { value: 1, cancelAndHoldAtTime: vi.fn(), cancelScheduledValues: vi.fn() }
    for (const name of ['setValueAtTime', 'setTargetAtTime', 'linearRampToValueAtTime']) {
      gain[name] = vi.fn(value => { gain.value = value })
    }
    const node = { ...audioNode(), gain }
    this.gains.push(node)
    return node
  }

  createAnalyser() {
    return { ...audioNode(), getFloatTimeDomainData: samples => samples.fill(.05) }
  }

  createBufferSource() {
    const node = { ...audioNode(), start: vi.fn(), stop: vi.fn() }
    this.sources.push(node)
    return node
  }

  createMediaElementSource(element) {
    const node = { ...audioNode(), element }
    this.elements.push(node)
    return node
  }

  decodeAudioData(_bytes, resolve) { resolve({ duration: 8 }) }
}

const audioResponse = () => ({ ok: true, arrayBuffer: async () => new ArrayBuffer(8) })

function mountAudio() {
  FakeAudioContext.instances = []
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'setInterval', 'clearInterval', 'performance'] })
  vi.stubGlobal('AudioContext', FakeAudioContext)
  const fetchAudio = vi.fn(async () => audioResponse())
  vi.stubGlobal('fetch', fetchAudio)
  const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
  const listeners = vi.spyOn(document, 'addEventListener')
  localStorage.removeItem('zhiya.reader.sound')
  const page = ref('1:1'), recording = ref(false), voice = shallowRef(null), narration = shallowRef(null)
  let sound
  const wrapper = mount(defineComponent({
    setup() {
      sound = useReaderAudio({ active: true, page, recording, voice, narration })
      return () => null
    },
  }))
  const click = listeners.mock.calls.find(([name, , capture]) => name === 'click' && capture)[1]
  return { wrapper, sound, click, page, recording, voice, narration, hidden, fetchAudio }
}

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  localStorage.removeItem('zhiya.reader.sound')
})

it('waits for a trusted gesture, shares one context and fades cached loops on navigation', async () => {
  const { wrapper, sound, click, page, fetchAudio } = mountAudio()
  const timings = []
  const listener = event => timings.push(event.detail)
  window.addEventListener('zhiya:ambient-playback', listener)
  try {
    sound.setAmbientEnabled(true)
    click({ isTrusted: false })
    expect(FakeAudioContext.instances).toHaveLength(0)
    click({ isTrusted: true })
    await flushPromises()
    const [context] = FakeAudioContext.instances
    await vi.advanceTimersByTimeAsync(20)
    expect(context.resume).toHaveBeenCalledOnce()
    expect(fetchAudio).toHaveBeenCalledExactlyOnceWith('/assets/reader-sound/breeze.mp3', expect.any(Object))
    const [first] = context.sources
    expect(first.loop).toBe(true)
    expect(first.start).toHaveBeenCalledOnce()
    expect(context.gains.at(-1).gain.linearRampToValueAtTime).toHaveBeenCalledWith(1, 1.22)
    expect(timings[0]).toMatchObject({
      result: 'playing', clickedAt: expect.any(Number), unlockedAt: expect.any(Number),
      requestAt: expect.any(Number), loadedAt: expect.any(Number), decodedAt: expect.any(Number),
      startedAt: expect.any(Number), firstSignalAt: expect.any(Number),
    })
    const fade = context.gains.at(-1).gain
    page.value = '1:2'
    await flushPromises()
    expect(fade.setTargetAtTime).toHaveBeenCalledWith(0, 1, .04)
    expect(first.stop).toHaveBeenCalledWith(1.24)
    expect(context.sources.filter(node => node.loop)).toHaveLength(2)
    expect(fetchAudio.mock.calls.map(([url]) => url)).toEqual(['/assets/reader-sound/breeze.mp3', '/assets/reader-sound/page.mp3'])
    sound.settings.scene = 'rain'
    await flushPromises()
    expect(fetchAudio).toHaveBeenLastCalledWith('/assets/reader-sound/rain.mp3', expect.any(Object))
    click({ isTrusted: true })
    expect(FakeAudioContext.instances).toHaveLength(1)
    sound.setAmbientEnabled(false)
    expect(context.sources.filter(node => node.loop).at(-1).stop).toHaveBeenCalled()
  } finally {
    window.removeEventListener('zhiya:ambient-playback', listener)
    wrapper.unmount()
  }
})

it('mixes four independent gains, ducks on voice, and stops ambient for recording and background', async () => {
  const { wrapper, sound, click, page, voice, narration, recording, hidden, fetchAudio } = mountAudio()
  click({ isTrusted: true })
  sound.setAmbientEnabled(true)
  await flushPromises()
  const [context] = FakeAudioContext.instances
  const [master, ambientGain, sfx, voiceGain, narrationGain] = context.gains.map(node => node.gain)
  try {
    voice.value = reply()
    narration.value = reply()
    sound.configure(voice.value, 'yayaVoice')
    await nextTick()
    expect(context.elements).toHaveLength(2)
    expect(ambientGain.setTargetAtTime).toHaveBeenLastCalledWith(.05, 1, .04)
    Object.assign(sound.settings, { yayaVoice: .4, narration: .7, sfx: .3, ambient: .5, master: .8 })
    await nextTick()
    expect(master.value).toBe(.8)
    expect([voiceGain.value, narrationGain.value, sfx.value, ambientGain.value]).toEqual([.4, .7, .3, .1])
    expect(voice.value.volume).toBe(1)
    voice.value.dispatchEvent(new Event('ended'))
    await nextTick()
    expect(ambientGain.value).toBe(.5)
    recording.value = true
    await nextTick()
    expect(context.sources[0].stop).toHaveBeenCalledWith()
    recording.value = false
    await flushPromises()
    const beforeBackground = context.sources.at(-1)
    hidden.mockReturnValue(true)
    document.dispatchEvent(new Event('visibilitychange'))
    expect(beforeBackground.stop).toHaveBeenCalledWith()
    hidden.mockReturnValue(false)
    document.dispatchEvent(new Event('visibilitychange'))
    await flushPromises()
    expect(context.sources.at(-1)).not.toBe(beforeBackground)
    expect(fetchAudio).toHaveBeenCalledOnce()
    sound.settings.muted = true
    await nextTick()
    expect(master.value).toBe(0)
    page.value = '1:2'
    await flushPromises()
    expect(fetchAudio).toHaveBeenCalledOnce()
  } finally { wrapper.unmount() }
  expect(context.close).toHaveBeenCalledOnce()
  expect(context.elements.every(element => element.disconnect.mock.calls.length)).toBe(true)
})

it('silences fading tracks immediately when recording begins during a scene change', async () => {
  const { wrapper, sound, click, recording } = mountAudio()
  try {
    click({ isTrusted: true })
    sound.setAmbientEnabled(true)
    await flushPromises()
    const [context] = FakeAudioContext.instances
    const [oldLoop] = context.sources
    sound.settings.scene = 'rain'
    await flushPromises()
    expect(oldLoop.stop).toHaveBeenCalledWith(1.24)
    recording.value = true
    await nextTick()
    expect(oldLoop.stop).toHaveBeenLastCalledWith()
    expect(oldLoop.disconnect).toHaveBeenCalled()
  } finally { wrapper.unmount() }
})

it('surfaces a failed load and retries the same scene without replacing the context', async () => {
  const { wrapper, sound, click, fetchAudio } = mountAudio()
  fetchAudio.mockRejectedValueOnce(new Error('offline'))
  try {
    click({ isTrusted: true })
    sound.setAmbientEnabled(true)
    await flushPromises()
    expect(sound.ambientError.value).toBe(true)
    click({ isTrusted: true })
    expect(fetchAudio).toHaveBeenCalledOnce()
    sound.retryAmbient()
    await flushPromises()
    expect(sound.ambientError.value).toBe(false)
    expect(fetchAudio).toHaveBeenCalledTimes(2)
    expect(FakeAudioContext.instances).toHaveLength(1)
    expect(FakeAudioContext.instances[0].sources[0].start).toHaveBeenCalledOnce()
  } finally { wrapper.unmount() }
})
