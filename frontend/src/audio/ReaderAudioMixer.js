// An analyser is available only for a voice element that is routed through the reader.
const voiceAnalysers = new WeakMap()
export const analyserForVoice = element => voiceAnalysers.get(element)

export function createReaderMixer(channelNames) {
  let context, master, channels
  const media = new WeakMap()
  const connected = new Map()
  const buffers = new Map()
  const downloads = new Set()

  function unlock() {
    const Context = window.AudioContext || window.webkitAudioContext
    if (!Context) return Promise.reject(new Error('Web Audio unavailable'))
    try {
      if (!context) {
        context = new Context()
        master = context.createGain()
        master.connect(context.destination)
        channels = Object.fromEntries(channelNames.map(name => {
          const node = context.createGain()
          node.connect(master)
          return [name, node]
        }))
      }
      if (context.state === 'running') return Promise.resolve()
      return context.resume()
    } catch (error) {
      return Promise.reject(error)
    }
  }

  function detach(entry) {
    entry.source.disconnect()
    entry.analyser?.disconnect()
    voiceAnalysers.delete(entry.element)
  }

  function attach(element, channel) {
    let entry = media.get(element)
    // A previously routed element needs its graph even while Safari is interrupted.
    if (!entry && context?.state !== 'running') return false
    if (connected.get(channel) === entry && entry) return true
    if (!entry) {
      const src = element.currentSrc || element.src
      try {
        // Web Audio outputs silence for a cross-origin media fetch without CORS.
        if (src && new URL(src, location.href).origin !== location.origin) return false
        entry = { element, source: context.createMediaElementSource(element) }
        media.set(element, entry)
      } catch { return false }
    }
    const previous = connected.get(channel)
    if (previous) detach(previous)
    for (const [name, active] of connected) {
      if (active === entry) {
        detach(entry)
        connected.delete(name)
      }
    }
    if (channel === 'yayaVoice') {
      entry.analyser ??= context.createAnalyser()
      entry.analyser.fftSize = 512
      entry.source.connect(entry.analyser)
      entry.analyser.connect(channels[channel])
      voiceAnalysers.set(element, entry.analyser)
    } else {
      entry.source.connect(channels[channel])
    }
    connected.set(channel, entry)
    return true
  }

  function buffer(name) {
    if (buffers.has(name)) return buffers.get(name)
    const controller = new AbortController()
    downloads.add(controller)
    const timing = { requestAt: performance.now() }
    const timeout = setTimeout(() => controller.abort(), 8000)
    const loaded = (async () => {
      let bytes
      try {
        const response = await fetch('/assets/reader-sound/' + name + '.mp3', { signal: controller.signal })
        if (!response.ok) throw new Error('Audio request failed')
        bytes = await response.arrayBuffer()
        timing.loadedAt = performance.now()
      } catch {
        throw new Error('fetch')
      } finally {
        clearTimeout(timeout)
        downloads.delete(controller)
      }
      let decodeDeadline
      try {
        // Older Safari supports the callback form even when it does not return a promise.
        const decoded = await new Promise((resolve, reject) => {
          decodeDeadline = setTimeout(reject, 2000)
          context.decodeAudioData(bytes, resolve, reject)
        })
        timing.decodedAt = performance.now()
        return decoded
      } catch { throw new Error('decode') } finally { clearTimeout(decodeDeadline) }
    })()
    const entry = { loaded, timing }
    buffers.set(name, entry)
    void loaded.catch(() => { if (buffers.get(name) === entry) buffers.delete(name) })
    return entry
  }

  function dispose() {
    for (const download of downloads) download.abort()
    for (const entry of connected.values()) detach(entry)
    connected.clear()
    buffers.clear()
    if (!context) return
    for (const channel of Object.values(channels)) channel.disconnect()
    master.disconnect()
    void context.close().catch(() => {})
  }

  return { unlock, attach, buffer, dispose, get context() { return context }, get channels() { return channels }, get master() { return master } }
}
