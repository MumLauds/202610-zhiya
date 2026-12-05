import { analyserForVoice } from '../audio/ReaderAudioMixer'

const closedMouth = { open: 0, round: 0 }
const meters = new WeakMap()

function measuredMouth(analyser) {
  if (!analyser || analyser.context.state !== 'running') return null
  if (!meters.has(analyser)) meters.set(analyser, {
    samples: new Uint8Array(analyser.fftSize),
    bands: new Uint8Array(analyser.frequencyBinCount),
    signal: false,
  })
  const meter = meters.get(analyser)
  analyser.getByteTimeDomainData(meter.samples)
  let power = 0
  for (const value of meter.samples) power += ((value - 128) / 128) ** 2
  if (power > 0) meter.signal = true
  if (!meter.signal) return null
  const open = Math.min(1, Math.max(0, (Math.sqrt(power / meter.samples.length) - .008) * 7))
  analyser.getByteFrequencyData(meter.bands)
  const hz = analyser.context.sampleRate / analyser.fftSize
  let low = 0, high = 0
  for (let i = 1; i < meter.bands.length && i * hz < 3200; i++) {
    if (i * hz < 850) low += meter.bands[i] ** 2
    else high += meter.bands[i] ** 2
  }
  return { open, round: open * Math.min(1, 1.4 * low / (low + high + 1)) }
}

export function sampleVoice(media, speaking, seconds = performance.now() / 1000) {
  if (!speaking || media && (media.paused || media.ended || media.readyState < 3)) return closedMouth
  const measured = media && measuredMouth(analyserForVoice(media))
  if (measured) return measured
  // Native speech and browsers without analyser samples still get a small speaking motion.
  const time = media?.currentTime ?? seconds
  const open = .26 * Math.max(0, Math.sin(time * 19)) * (.7 + .3 * Math.cos(time * 7))
  return { open, round: open * .32 }
}
