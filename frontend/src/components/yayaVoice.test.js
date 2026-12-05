import { afterEach, expect, it, vi } from 'vitest'
import { createReaderMixer } from '../audio/ReaderAudioMixer'
import { sampleVoice } from './yayaVoice'

afterEach(() => vi.unstubAllGlobals())

it('falls back before the shared analyser receives samples and closes the mouth during real pauses', async () => {
  let sample = 128
  const gain = () => ({ connect: vi.fn(), disconnect: vi.fn() })
  const source = gain()
  const close = vi.fn().mockResolvedValue(undefined)
  const media = { paused: false, readyState: 4, currentTime: .08, captureStream: vi.fn() }
  const createMediaElementSource = vi.fn(() => source)
  vi.stubGlobal('AudioContext', class {
    state = 'running'
    sampleRate = 48000
    createGain = gain
    createMediaElementSource = createMediaElementSource
    close = close
    createAnalyser() {
      return {
        ...gain(),
        context: this,
        frequencyBinCount: 256,
        getByteTimeDomainData: buffer => buffer.fill(sample),
        getByteFrequencyData: buffer => buffer.fill(50),
      }
    }
  })

  const mixer = createReaderMixer(['yayaVoice'])
  try {
    await mixer.unlock()
    expect(mixer.attach(media, 'yayaVoice')).toBe(true)
    const starting = sampleVoice(media, true)
    expect(starting.open).toBeGreaterThan(0)
    expect(starting.open).toBeLessThanOrEqual(.26)

    sample = 151
    expect(sampleVoice(media, true).open).toBeGreaterThan(starting.open)
    sample = 128
    expect(sampleVoice(media, true)).toEqual({ open: 0, round: 0 })
    expect(mixer.attach(media, 'yayaVoice')).toBe(true)
    expect(createMediaElementSource).toHaveBeenCalledExactlyOnceWith(media)
    expect(media.captureStream).not.toHaveBeenCalled()
  } finally { mixer.dispose() }

  expect(source.disconnect).toHaveBeenCalledOnce()
  expect(close).toHaveBeenCalledOnce()
})
