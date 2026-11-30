import manifest from './clips.json'
import { createPlayer } from './player.js'

const status = document.querySelector('#playback-status')
const stopButton = document.querySelector('#stop')
const notes = document.querySelector('#notes')
const volume = document.querySelector('#volume')
const storageKey = 'zhiya.ui-sound-audition.review'

function updateStatus(message, active) {
  status.textContent = message
  stopButton.disabled = !active
}

const player = createPlayer(updateStatus)
const groups = new Map()

function readReview() {
  try {
    return JSON.parse(localStorage.getItem(storageKey)) || {}
  } catch {
    return {}
  }
}

const saved = readReview()

function review() {
  return {
    picks: Object.fromEntries([...groups].filter(([, group]) => group.chosen.value)
      .map(([id, group]) => [id, group.chosen.value])),
    notes: notes.value,
  }
}

function saveReview() {
  try {
    localStorage.setItem(storageKey, JSON.stringify(review()))
  } catch {
    document.querySelector('.review-actions small').textContent = '浏览器暂时无法保存，仍可导出本次记录。'
  }
}

function option(value, label) {
  return new Option(label, value)
}

function clipStep(clip, at) {
  return { url: new URL('./audio/' + clip.id + '.mp3', import.meta.url).href, at }
}

function playClip(clip, title) {
  return player.play([clipStep(clip, 0)], title + ' · ' + clip.label)
}

for (const { id, title, hint, clips } of manifest.groups) {
  const group = document.querySelector('#category-template').content.firstElementChild.cloneNode(true)
  const heading = group.querySelector('h2')
  heading.id = 'category-' + id
  heading.textContent = title
  group.setAttribute('aria-labelledby', heading.id)
  group.querySelector('.category-hint').textContent = hint
  const list = group.querySelector('.candidates')
  const a = group.querySelector('.slot-a')
  const b = group.querySelector('.slot-b')
  const chosen = group.querySelector('.chosen')
  const compare = group.querySelector('.compare')
  const byId = new Map()
  chosen.append(option('', '暂未选择'))
  for (const [clipId, sourceId, label, duration] of clips) {
    const clip = { id: clipId, label, duration }
    byId.set(clipId, clip)
    const [original, author, number, sourceDuration] = manifest.sources[sourceId]
    const row = document.querySelector('#candidate-template').content.firstElementChild.cloneNode(true)
    row.querySelector('h3').textContent = label
    row.querySelector('.candidate-detail').textContent = author + ' · CC0 · 原始 ' +
      sourceDuration.toFixed(3) + ' 秒 · 试听 ' + duration.toFixed(3) + ' 秒'
    const sourceLink = row.querySelector('.source')
    sourceLink.href = 'https://freesound.org/people/' + author + '/sounds/' + number + '/'
    sourceLink.textContent = original + ' ↗'
    const preview = row.querySelector('.preview')
    preview.setAttribute('aria-label', '试听' + label)
    preview.addEventListener('click', () => playClip(clip, title))
    list.append(row)
    for (const select of [a, b, chosen]) select.append(option(clipId, label))
  }
  a.value = clips[0][0]
  b.value = clips[1][0]
  chosen.value = byId.has(saved.picks?.[id]) ? saved.picks[id] : ''
  chosen.addEventListener('change', saveReview)
  for (const [select, other] of [[a, b], [b, a]]) {
    select.addEventListener('change', () => {
      if (select.value === other.value) other.value = [...byId.keys()].find(key => key !== select.value)
    })
  }
  compare.addEventListener('click', () => {
    const first = byId.get(a.value)
    const second = byId.get(b.value)
    void player.play([clipStep(first, 0), clipStep(second, first.duration + 0.45)],
      title + ' · A ' + first.label + ' → B ' + second.label)
  })
  groups.set(id, { a, b, chosen, byId })
  document.querySelector('#categories').append(group)
}

function runScenario(button) {
  const slot = document.querySelector('input[name="scenario-set"]:checked').value
  const selected = id => {
    const group = groups.get(id)
    return group.byId.get(group[slot].value)
  }
  const label = button.textContent + ' · ' + slot.toUpperCase()
  const sequences = {
    navigation: [['click', 0], ['click', 0.55], ['select', 1.1], ['click', 1.65], ['select', 2.2]],
    profiles: [['success', 0], ['select', 0.75], ['success', 1.5], ['select', 2.25]],
    narration: [['paper', 0.6], ['paper', 2.5], ['paper', 4.25]],
    reply: [['yaya', 0.05], ['click', 1.3], ['select', 2.0], ['paper', 3.0]],
  }
  const narrationUrls = {
    narration: '/demo/audio/b002-p1.mp3',
    reply: '/demo/audio/b002-p3.mp3',
  }
  const scenario = button.dataset.scenario
  if (scenario === 'clicks' || scenario === 'pages') {
    const clip = selected(scenario === 'clicks' ? 'click' : 'paper')
    const spacing = scenario === 'clicks' ? 0.22 : Math.max(0.63, clip.duration + 0.04)
    return player.play(Array.from({ length: 10 }, (_, index) => clipStep(clip, index * spacing)), label)
  }
  const steps = sequences[scenario].map(([id, at]) => clipStep(selected(id), at))
  return player.play(steps, label, narrationUrls[scenario])
}

for (const button of document.querySelectorAll('[data-scenario]')) {
  button.addEventListener('click', () => runScenario(button))
}

notes.value = typeof saved.notes === 'string' ? saved.notes : ''
notes.addEventListener('input', saveReview)
document.querySelector('#export-review').addEventListener('click', () => {
  const url = URL.createObjectURL(new Blob([JSON.stringify(review(), null, 2)], { type: 'application/json' }))
  const link = document.createElement('a')
  link.href = url
  link.download = 'zhiya-sound-audition.json'
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
})
volume.addEventListener('input', () => {
  player.setVolume(Number(volume.value) / 100)
  document.querySelector('#volume-value').textContent = volume.value + '%'
})
function stopPlayback() {
  player.stop()
  updateStatus('已停止。', false)
}
stopButton.addEventListener('click', stopPlayback)
document.addEventListener('visibilitychange', () => {
  if (document.hidden && !stopButton.disabled) stopPlayback()
})
window.addEventListener('pagehide', () => {
  if (!stopButton.disabled) stopPlayback()
  player.dispose()
})
