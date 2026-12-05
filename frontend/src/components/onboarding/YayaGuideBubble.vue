<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import wave from '../../assets/yaya-onboarding/welcome.webp'
import book from '../../assets/yaya-onboarding/book.webp'
import celebrate from '../../assets/yaya-onboarding/complete.webp'
import smile from '../../assets/yaya-stickers/smile.webp'
import wink from '../../assets/yaya-stickers/wink.webp'

const props = defineProps({
  title: { type: String, required: true },
  pose: { type: String, default: 'book' },
  anchor: { type: String, default: '' },
  action: { type: String, default: '' },
  dismiss: { type: String, default: '' },
  hideArrow: Boolean,
})
const emit = defineEmits(['action', 'dismiss'])
const pictures = { wave, book, celebrate, smile }
const bubble = ref(null)
const anchored = ref(false)
const arrow = ref('')
const direction = ref('down')
let targets = []
let observer
let changes
let frame

function measure() {
  const first = targets[0]?.getBoundingClientRect()
  const last = targets.at(-1)?.getBoundingClientRect()
  const area = bubble.value?.getBoundingClientRect()
  if (!first?.width || !area?.width) return
  arrow.value = Math.max(18, Math.min(area.width - 18, (first.left + last.right) / 2 - area.left)) + 'px'
  direction.value = first.top >= area.top ? 'down' : 'up'
}

function schedule() {
  if (frame != null) return
  frame = requestAnimationFrame(() => { frame = null; measure() })
}

function connect() {
  const current = props.anchor ? Array.from(document.querySelectorAll(props.anchor)).filter(node => node.getClientRects().length) : []
  if (current.length === targets.length && current.every((item, index) => item === targets[index])) return
  for (const target of targets) target.removeAttribute('data-guide-active')
  observer?.disconnect()
  targets = current
  anchored.value = Boolean(targets.length)
  if (!anchored.value) return
  for (const target of targets) {
    target.setAttribute('data-guide-active', '')
    observer?.observe(target)
  }
  if (bubble.value) observer?.observe(bubble.value)
  nextTick(schedule)
}

onMounted(() => {
  if (!props.anchor) return
  if (typeof ResizeObserver !== 'undefined') observer = new ResizeObserver(schedule)
  changes = new MutationObserver(connect)
  changes.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['data-guide', 'data-guide-id', 'disabled'] })
  connect()
  window.addEventListener('resize', schedule)
  window.addEventListener('scroll', schedule, true)
})
watch(() => props.anchor, connect, { flush: 'post' })
onBeforeUnmount(() => {
  window.removeEventListener('resize', schedule)
  window.removeEventListener('scroll', schedule, true)
  if (frame != null) cancelAnimationFrame(frame)
  for (const target of targets) target.removeAttribute('data-guide-active')
  observer?.disconnect()
  changes?.disconnect()
})
</script>

<template>
  <aside v-show="!anchor || anchored" ref="bubble" class="yaya-guide-bubble" :class="{ anchored: anchored && !hideArrow, 'guide-celebrate': pose === 'celebrate' }"
    :aria-label="title" :data-arrow="direction" :style="{ '--guide-arrow': arrow }">
    <span class="yaya-guide-art" aria-hidden="true">
      <img :src="pictures[pose]" alt="" width="64" height="64">
      <img v-if="pose === 'smile'" class="guide-wink" :src="wink" alt="" width="64" height="64">
    </span>
    <div class="yaya-guide-copy">
      <strong>{{ title }}</strong>
      <div v-if="$slots.default" class="yaya-guide-note"><slot /></div>
      <div v-if="action || dismiss || $slots.actions" class="yaya-guide-actions">
        <button v-if="action" class="yaya-guide-action" type="button" @click="emit('action')">{{ action }}</button>
        <slot name="actions" />
        <button v-if="dismiss" class="yaya-guide-dismiss" type="button" @click="emit('dismiss')">{{ dismiss }}</button>
      </div>
    </div>
  </aside>
</template>

<style scoped>
.yaya-guide-bubble {
  position: relative; isolation: isolate; display: grid; grid-template-columns: auto minmax(0, 1fr);
  align-items: center; gap: .65rem; width: min(100%, 28rem); min-width: 0; margin-block: .65rem;
  padding: .65rem .8rem; color: #374d30; background: #fff9e9; border: 1px solid #d6c895;
  border-radius: 1rem; box-shadow: 0 3px 12px #53420c18; text-align: start; animation: guide-peek .24s ease-out both;
}
.yaya-guide-bubble.anchored::after {
  content: ''; position: absolute; z-index: -1; left: var(--guide-arrow, 24px); width: 10px; height: 10px;
  background: inherit; border: solid #d6c895; border-width: 0 1px 1px 0; transform: translateX(-50%) rotate(45deg);
  bottom: -6px;
}
.yaya-guide-bubble[data-arrow="up"]::after { top: -6px; bottom: auto; transform: translateX(-50%) rotate(225deg); }
.yaya-guide-art { position: relative; display: block; width: clamp(44px, 8vw, 66px); }
.yaya-guide-art img { display: block; width: 100%; height: auto; object-fit: contain; }
.yaya-guide-art .guide-wink { position: absolute; inset: 0; opacity: 0; animation: guide-blink 7s step-end infinite; }
.guide-celebrate .yaya-guide-art { animation: guide-cheer .52s ease-out both; }
.yaya-guide-copy { min-width: 0; overflow-wrap: anywhere; }
.yaya-guide-copy > strong { font-size: .98rem; line-height: 1.3; }
.yaya-guide-note { margin-top: .22rem; font-size: .86rem; line-height: 1.5; color: #5c523c; }
.yaya-guide-actions { display: flex; align-items: center; flex-wrap: wrap; gap: .3rem .5rem; margin-top: .3rem; }
.yaya-guide-actions button { min-height: 36px; max-width: 100%; padding: .22rem .65rem; border-radius: 999px; font-size: .83rem; font-weight: 700; }
.yaya-guide-action { color: #fff; background: #416e39; border: 1px solid #416e39; }
.yaya-guide-dismiss { color: #3f5934; background: transparent; border: 1px solid transparent; }
.yaya-guide-actions button:focus-visible { outline: 2px solid #487742; outline-offset: 2px; }
@keyframes guide-peek { from { opacity: 0; transform: translateY(5px); } }
@keyframes guide-cheer { 45% { transform: rotate(-7deg) translateY(-3px); } }
@keyframes guide-blink { 88% { opacity: 1; } 91% { opacity: 0; } }
@media (max-width: 620px) {
  .yaya-guide-bubble { gap: .5rem; padding: .55rem .65rem; }
  .yaya-guide-actions button { min-height: 44px; }
  .yaya-guide-art .guide-wink { animation: none; }
}
@media (prefers-reduced-motion: reduce) {
  .yaya-guide-bubble, .guide-celebrate .yaya-guide-art, .yaya-guide-art .guide-wink { animation: none; }
}
:global([data-guide-active]) { outline: 2px solid #668c49; outline-offset: 2px; }
:global(.wheel-book[data-guide-active]) { outline: none; }
:global(.wheel-book[data-guide-active] .wheel-cover) { box-shadow: 0 0 0 3px #789b51, 0 5px 14px #36601944; }
</style>
