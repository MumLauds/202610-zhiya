<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { sampleVoice } from './yayaVoice'

const props = defineProps({
  media: Object,
  speaking: Boolean,
  compact: Boolean,
})
const host = ref(null)
const mouth = ref({ open: 0, round: 0 })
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
watch(() => [props.media, props.speaking], ([media, speaking], _, cleanup) => {
  if (!speaking || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return
  let frame
  function update(seconds) {
    mouth.value = sampleVoice(media, true, seconds / 1000)
    frame = requestAnimationFrame(update)
  }
  frame = requestAnimationFrame(update)
  cleanup(() => {
    cancelAnimationFrame(frame)
    mouth.value = { open: 0, round: 0 }
  })
}, { immediate: true })
onMounted(() => window.addEventListener('resize', keepOnScreen))
onBeforeUnmount(() => window.removeEventListener('resize', keepOnScreen))
</script>

<template>
  <span v-if="position" class="yaya-avatar-space" aria-hidden="true"
    :style="{ width: floatingStyle.width, height: floatingStyle.height }"></span>
  <component
    :is="compact ? 'span' : 'button'" ref="host" v-bind="$attrs" class="yaya-avatar"
    :type="compact ? undefined : 'button'"
    :class="{ 'yaya-avatar--floating': position, 'yaya-avatar--dragging': dragging, 'yaya-avatar--compact': compact }"
    :style="floatingStyle" :aria-label="compact ? undefined : '芽芽，可拖动，按方向键移动'"
    @pointerdown="startDrag" @pointermove="moveDrag" @pointerup="endDrag"
    @pointercancel="endDrag" @lostpointercapture="endDrag" @keydown="moveWithKeys"
  >
    <svg viewBox="0 0 304 352" role="img" aria-label="芽芽">
      <image href="/assets/mascot/yaya-reading-preview.webp" width="304" height="352" />
      <ellipse v-if="mouth.open > .035" class="yaya-speaking-mouth" cx="150" cy="157"
        :rx="7 - mouth.round * 2" :ry="1.2 + mouth.open * 5" fill="#75453a" />
    </svg>
  </component>
</template>

<style scoped>
.yaya-avatar { display: block; position: relative; width: 118px; height: 138px; padding: 0; border: 0; background: transparent; cursor: grab; touch-action: none; user-select: none; }
.yaya-avatar-space { display: block; }
.yaya-avatar.yaya-avatar--floating { position: fixed; right: auto; bottom: auto; max-width: none; z-index: 35; }
.yaya-avatar.yaya-avatar--dragging { cursor: grabbing; }
.yaya-avatar.yaya-avatar--compact { flex: none; width: 55px; height: 56px; overflow: hidden; cursor: auto; touch-action: auto; }
.yaya-avatar--compact::before { content: none; }
.yaya-avatar--compact svg { height: auto; object-position: center top; }
.yaya-avatar::before { content: ''; position: absolute; inset: auto 19% 1.8%; height: 6%; background: radial-gradient(ellipse, #5f512e36, transparent 70%); }
.yaya-avatar:focus-visible { outline: 2px solid #397c52; border-radius: 24px; }
.yaya-avatar svg { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; }
</style>
