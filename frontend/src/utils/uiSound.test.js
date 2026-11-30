import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

let ui, contexts, requests, tick

class TestAudioContext {
  state = 'suspended'
  destination = {}
  nodes = []
  gain = { value: 0 }
  constructor() { contexts.push(this) }
  createGain() { return { gain: this.gain, connect() {} } }
  resume = vi.fn(async () => { this.state = 'running' })
  close = vi.fn(async () => { this.state = 'closed' })
  createBufferSource() {
    const source = { start: vi.fn(), stop: vi.fn(), connect: vi.fn(), disconnect: vi.fn() }
    this.nodes.push(source)
    return source
  }
  decodeAudioData(bytes, success) { success({ bytes }) }
}

beforeEach(async () => {
  vi.resetModules()
  localStorage.clear()
  contexts = []
  tick = 0
  vi.spyOn(performance, 'now').mockImplementation(() => tick)
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false)
  vi.stubGlobal('AudioContext', TestAudioContext)
  requests = vi.fn(async () => ({ ok: true, arrayBuffer: async () => new ArrayBuffer(1) }))
  vi.stubGlobal('fetch', requests)
  ui = await import('./uiSound')
})

afterEach(() => {
  ui.disposeUiSounds()
  vi.unstubAllGlobals()
})

describe('shared UI sound engine', () => {
  it('retries a failed preload on playback and keeps successful clips cached', async () => {
    requests.mockRejectedValueOnce(new Error('offline'))
    await ui.unlockUiAudio()
    // The first preload is click-soft. Wait until all nine requests settle.
    await Promise.allSettled(requests.mock.results.map(result => result.value))
    expect(await ui.playUiSound('click')).toBe(true)
    expect(requests.mock.calls.filter(([url]) => url.endsWith('/click-soft.mp3'))).toHaveLength(2)
    await ui.preloadUiSounds()
    expect(requests).toHaveBeenCalledTimes(10)
  })

  it('stays silent before a gesture, preloads once and reuses one context', async () => {
    expect(await ui.playUiSound('pageFlip')).toBe(false)
    expect(requests).not.toHaveBeenCalled()
    expect(contexts).toHaveLength(0)
    expect(await Promise.all([ui.unlockUiAudio(), ui.unlockUiAudio()])).toEqual([true, true])
    await ui.preloadUiSounds()
    expect(requests).toHaveBeenCalledTimes(9)
    expect(contexts).toHaveLength(1)
    expect(contexts[0].resume).toHaveBeenCalledTimes(1)
    expect(await ui.playUiSound('pageFlip')).toBe(true)
    expect(contexts[0].nodes[0].start).toHaveBeenCalledTimes(1)
    await ui.preloadUiSounds()
    expect(requests).toHaveBeenCalledTimes(9)
  })

  it('applies preferences across reloads and stops in-flight audio when turned off', async () => {
    await ui.unlockUiAudio()
    expect(contexts[0].gain.value).toBe(0.2)
    expect(await ui.playUiSound('yaya')).toBe(true)
    ui.setSoundVolume(0.36)
    expect(contexts[0].gain.value).toBe(0.36)
    ui.setSoundEnabled(false)
    expect(contexts[0].nodes[0].stop).toHaveBeenCalledTimes(1)
    expect(await ui.playUiSound('click')).toBe(false)
    ui.disposeUiSounds()
    expect(contexts[0].close).toHaveBeenCalledTimes(1)
    vi.resetModules()
    ui = await import('./uiSound')
    expect(ui.uiSoundSettings).toMatchObject({ enabled: false, volume: 0.36 })
  })

  it('limits rapid and overlapping effects, lowers gain during speech, and stops for recording', async () => {
    await ui.unlockUiAudio()
    const audio = contexts[0]
    expect(await ui.playUiSound('yaya')).toBe(true)
    expect(await ui.playUiSound('click')).toBe(false)
    tick = 100
    ui.setUiSpeechActivity(true, false)
    expect(audio.gain.value).toBeCloseTo(0.06)
    expect(await ui.playUiSound('pageFlip')).toBe(true)
    tick = 200
    expect(await ui.playUiSound('success')).toBe(false)
    audio.nodes[0].onended()
    expect(await ui.playUiSound('success')).toBe(true)
    ui.setUiSpeechActivity(false, true)
    expect(audio.nodes[1].stop).toHaveBeenCalledOnce()
    expect(audio.nodes[2].stop).toHaveBeenCalledOnce()
    expect(await ui.playUiSound('click')).toBe(false)
    expect(audio.gain.value).toBe(0.2)
  })

  it('drops queued effects on backgrounding and tolerates missing assets', async () => {
    let respond
    requests.mockImplementation(async (url) => {
      if (!url.endsWith('open.mp3')) throw new Error('offline')
      return new Promise(resolve => { respond = resolve })
    })
    const removeListeners = ui.initUiSounds()
    try {
      await ui.unlockUiAudio()
      const openSound = ui.playUiSound('open')
      vi.mocked(Object.getOwnPropertyDescriptor(document, 'hidden').get).mockReturnValue(true)
      document.dispatchEvent(new Event('visibilitychange'))
      vi.mocked(Object.getOwnPropertyDescriptor(document, 'hidden').get).mockReturnValue(false)
      respond({ ok: true, arrayBuffer: async () => new ArrayBuffer(1) })
      expect(await openSound).toBe(false)
      tick = 100
      expect(await ui.playUiSound('yaya')).toBe(false)
      expect(contexts[0].nodes).toHaveLength(0)
    } finally {
      removeListeners()
    }
  })
})
