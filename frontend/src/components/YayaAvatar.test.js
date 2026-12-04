import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import YayaAvatar from './YayaAvatar.vue'
import { sampleVoice } from './yayaVoice'

const { createYaya, analyserForVoice } = vi.hoisted(() => ({ createYaya: vi.fn(), analyserForVoice: vi.fn() }))
vi.mock('./yayaScene', () => ({ createYaya }))
vi.mock('../audio/ReaderAudioMixer', () => ({ analyserForVoice }))

afterEach(() => {
  createYaya.mockReset()
  analyserForVoice.mockReset()
  vi.unstubAllGlobals()
})

it('uses the shared signal for mouth shape and closes immediately when speech ends', () => {
  const media = { paused: false, ended: false, readyState: 4, currentTime: .08 }
  const analyser = {
    context: { state: 'running', sampleRate: 16000 },
    fftSize: 512, frequencyBinCount: 256,
    getByteTimeDomainData: vi.fn(samples => samples.fill(166)),
    getByteFrequencyData: bands => { bands.fill(0); bands[10] = 250 },
  }
  analyserForVoice.mockReturnValue(analyser)
  expect(sampleVoice(media, true)).toEqual({ open: 1, round: 1 })
  analyser.getByteTimeDomainData.mockImplementation(samples => samples.fill(128))
  expect(sampleVoice(media, true)).toEqual({ open: 0, round: 0 })
  expect(sampleVoice(media, false)).toEqual({ open: 0, round: 0 })
  media.ended = true
  expect(sampleVoice(media, true)).toEqual({ open: 0, round: 0 })
})

it('uses a restrained fallback when Safari has no samples and never animates a paused clip', () => {
  const media = { paused: false, ended: false, readyState: 4, currentTime: .08 }
  const movement = sampleVoice(media, true)
  expect(movement.open).toBeGreaterThan(0)
  expect(movement.open).toBeLessThanOrEqual(.26)
  expect(sampleVoice(null, true, .08)).toEqual(movement)
  media.paused = true
  expect(sampleVoice(media, true)).toEqual({ open: 0, round: 0 })
})

it('falls back when WebGL fails and disposes an old or late model exactly once', async () => {
  vi.stubGlobal('WebGL2RenderingContext', function () {})
  vi.stubGlobal('IntersectionObserver', undefined)
  const first = { ready: () => true, dispose: vi.fn() }
  const late = { ready: () => true, dispose: vi.fn() }
  let finishLoad, loseContext
  createYaya.mockRejectedValueOnce(new Error('WebGL unavailable'))
    .mockImplementationOnce(async (_host, _props, _sample, onLost) => {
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
