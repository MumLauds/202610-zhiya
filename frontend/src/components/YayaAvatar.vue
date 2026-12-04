<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { measureVoice } from './yayaVoice'

const props = defineProps({
  media: Object,
  speaking: Boolean,
  listening: Boolean,
  thinking: Boolean,
  compact: Boolean,
  enabled: { type: Boolean, default: true },
})
const host = ref(null)
const ready = ref(false)
const position = ref(null)
const dragging = ref(false)
const floatingStyle = computed(() => {
  if (!position.value) return
  const { left, top, width, height } = position.value
  return { left: `${left}px`, top: `${top}px`, width: `${width}px`, height: `${height}px` }
})
let grab = null
let dragged = false

function place(left, top, { width, height }) {
  position.value = {
    left: Math.min(Math.max(left, 0), Math.max(0, window.innerWidth - width)),
    top: Math.min(Math.max(top, 0), Math.max(0, window.innerHeight - height)),
    width, height,
  }
}

function startDrag(event) {
  if (props.compact || grab || event.button !== 0) return
  grab = { id: event.pointerId, x: event.clientX, y: event.clientY, rect: host.value.getBoundingClientRect() }
  dragged = false
  host.value.setPointerCapture(event.pointerId)
}

function moveDrag(event) {
  if (grab?.id !== event.pointerId) return
  const dx = event.clientX - grab.x
  const dy = event.clientY - grab.y
  if (!dragged && Math.hypot(dx, dy) < 6) return
  dragged = true
  dragging.value = true
  place(grab.rect.left + dx, grab.rect.top + dy, grab.rect)
}

function endDrag(event) {
  if (grab?.id !== event.pointerId) return
  grab = null
  dragging.value = false
}

function wave(event) {
  if (!dragged || !event.detail) actor?.wave()
}

function moveWithKeys(event) {
  if (props.compact) return
  const offsets = { ArrowLeft: [-16, 0], ArrowRight: [16, 0], ArrowUp: [0, -16], ArrowDown: [0, 16] }
  const offset = offsets[event.key]
  if (!offset) return
  event.preventDefault()
  const rect = host.value.getBoundingClientRect()
  place(rect.left + offset[0], rect.top + offset[1], rect)
}

function keepOnScreen() {
  if (position.value) place(position.value.left, position.value.top, position.value)
}
let actor, meter, loadVersion = 0, loadObserver
const closedMouth = { open: 0, round: 0 }
function sampleVoice() {
  if (!props.media && !props.speaking) return closedMouth
  const el = props.media
  if (el && (el.paused || el.ended || el.readyState < 3)) return closedMouth
  return meter?.sample() ?? closedMouth
}
watch(() => props.media, media => {
  meter?.dispose()
  meter = media && actor ? measureVoice(media) : null
})
async function mountActor(version) {
  try {
    const { createYaya } = await import('./yayaScene')
    if (version !== loadVersion) return
    const scene = await createYaya(host.value, props, sampleVoice, () => { ready.value = false },
      () => version === loadVersion)
    if (!scene) return
    if (version !== loadVersion) { scene.dispose(); return }
    actor = scene
    meter = props.media ? measureVoice(props.media) : null
    ready.value = scene.ready()
  } catch { /* Keep the preview from the same model if WebGL is unavailable. */ }
}

function releaseActor() {
  loadVersion++
  loadObserver?.disconnect()
  meter?.dispose()
  actor?.dispose()
  actor = meter = null
  ready.value = false
}

function scheduleActor() {
  if (!props.enabled || !host.value || !window.WebGL2RenderingContext) return
  const version = loadVersion
  if (!window.IntersectionObserver) { void mountActor(version); return }
  loadObserver = new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting || version !== loadVersion) return
    loadObserver.disconnect()
    void mountActor(version)
  })
  loadObserver.observe(host.value)
}

watch(() => props.enabled, () => { releaseActor(); scheduleActor() })
onMounted(() => {
  window.addEventListener('resize', keepOnScreen)
  scheduleActor()
})
onBeforeUnmount(() => {
  releaseActor()
  window.removeEventListener('resize', keepOnScreen)
})
</script>

<template>
  <span v-if="position" class="yaya-avatar-space" aria-hidden="true"
    :style="{ width: floatingStyle.width, height: floatingStyle.height }"></span>
  <button
    ref="host" v-bind="$attrs" class="yaya-avatar" type="button"
    :class="{ 'yaya-avatar--floating': position, 'yaya-avatar--dragging': dragging, 'yaya-avatar--compact': compact }"
    :style="floatingStyle" :data-yaya-render="ready ? '3d' : '2d'" :aria-label="compact ? '让芽芽挥手' : '芽芽，可拖动，按方向键移动'"
    :title="compact ? '轻点让芽芽挥手' : '拖动芽芽，轻点挥手'"
    @pointerdown="startDrag" @pointermove="moveDrag" @pointerup="endDrag"
    @pointercancel="endDrag" @lostpointercapture="endDrag"
    @click="wave" @keydown="moveWithKeys"
  >
    <img v-if="!ready" src="/assets/mascot/yaya-reading-preview.webp" alt="芽芽" draggable="false" />
  </button>
</template>

<style scoped>
.yaya-avatar { display: block; position: relative; width: 118px; height: 138px; padding: 0; border: 0; background: transparent; cursor: grab; touch-action: none; user-select: none; }
.yaya-avatar-space { display: block; }
.yaya-avatar.yaya-avatar--floating { position: fixed; right: auto; bottom: auto; max-width: none; z-index: 35; }
.yaya-avatar.yaya-avatar--dragging { cursor: grabbing; }
.yaya-avatar.yaya-avatar--compact { flex: none; width: 55px; height: 56px; overflow: hidden; cursor: pointer; touch-action: manipulation; }
.yaya-avatar--compact::before { content: none; }
@media (max-width: 560px) {
  .yaya-avatar.yaya-avatar--compact { width: 44px; height: 46px; }
}
.yaya-avatar::before { content: ''; position: absolute; inset: auto 19% 1.8%; height: 6%; background: radial-gradient(ellipse, #5f512e36, transparent 70%); }
.yaya-avatar:focus-visible { outline: 2px solid #397c52; border-radius: 24px; }
.yaya-avatar img, .yaya-avatar :deep(canvas) { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; }
</style>
