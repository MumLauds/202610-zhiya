<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { roundedTrapezoidPath } from '../utils/coverShape'

const props = defineProps({
  books: { type: Array, required: true },
  selectedId: { type: String, default: '' },
  starting: Boolean,
})

const emit = defineEmits(['select', 'start'])
const opening = ref(null)
const wheel = ref(null)
const dots = ref(null)
const panelWidth = ref(900)
const visibleDistance = computed(() => panelWidth.value < 520 ? 1 : 2)
const coverClipPath = roundedTrapezoidPath(87.9, 100)
const openingDuration = 740
let observer = null
let openingTimer
let touchStart
let ignoreClickUntil = 0

const selectedIndex = computed(() => Math.max(0, props.books.findIndex((book) => book.id === props.selectedId)))

function revealSelectedDot() {
  const strip = dots.value
  const dot = strip?.children[selectedIndex.value]
  if (!dot) return
  const right = dot.offsetLeft + dot.offsetWidth
  if (dot.offsetLeft < strip.scrollLeft) strip.scrollLeft = dot.offsetLeft
  else if (right > strip.scrollLeft + strip.clientWidth) strip.scrollLeft = right - strip.clientWidth
}

watch([selectedIndex, () => props.books.length], revealSelectedDot, { flush: 'post' })
watch(() => props.starting, (starting) => {
  if (!starting && openingTimer === undefined) opening.value = null
})
watch([() => props.selectedId, () => props.books], ([id, books]) => {
  if (opening.value && (opening.value.id !== id || !books.some(book => book.id === id))) {
    clearTimeout(openingTimer)
    openingTimer = undefined
    opening.value = null
  }
})

onMounted(() => {
  if (!wheel.value) return
  panelWidth.value = wheel.value.clientWidth || panelWidth.value
  observer = new ResizeObserver(([entry]) => {
    panelWidth.value = entry.contentRect.width
    revealSelectedDot()
  })
  observer.observe(wheel.value)
})

onBeforeUnmount(() => {
  observer?.disconnect()
  clearTimeout(openingTimer)
})

function offsetFor(index) {
  const count = props.books.length
  let offset = index - selectedIndex.value
  if (offset > count / 2) offset -= count
  if (offset < -count / 2) offset += count
  return offset
}

function styleFor(index) {
  const offset = offsetFor(index)
  const distance = Math.abs(offset)
  const direction = Math.sign(offset)
  const compact = panelWidth.value < 620
  const nearOffset = compact ? .40 : .31
  const farOffset = compact ? .82 : .55
  let spec
  if (distance === 0) {
    spec = { x: 0, y: 6, z: 62, scale: 1.12, rotate: 0, opacity: 1, layer: 90 }
  } else if (distance === 1) {
    spec = { x: direction * panelWidth.value * nearOffset, y: 13, z: 6, scale: .76, rotate: -direction * 17, opacity: .9, layer: 60 }
  } else if (distance === 2) {
    spec = { x: direction * panelWidth.value * farOffset, y: 18, z: -40, scale: .58, rotate: -direction * 22, opacity: .48, layer: 30 }
  } else {
    spec = { x: direction * panelWidth.value * (compact ? .98 : .70), y: 24, z: -80, scale: .5, rotate: -direction * 28, opacity: 0, layer: 10 }
  }
  const visible = distance <= visibleDistance.value
  return {
    '--wheel-x': `${spec.x * .77}px`,
    '--wheel-y': `${spec.y * 3}px`,
    '--wheel-z': `${spec.z}px`,
    '--wheel-scale': String(spec.scale),
    '--wheel-rotate-y': `${spec.rotate}deg`,
    '--wheel-opacity': String(visible ? spec.opacity : 0),
    '--wheel-layer': String(spec.layer),
    pointerEvents: visible ? 'auto' : 'none',
  }
}

function choose(book) {
  if (!opening.value && !props.starting) emit('select', book.id)
}

function openBook(book, index) {
  if (opening.value || props.starting) return
  if (index !== selectedIndex.value) return choose(book)
  if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return emit('start', book)
  opening.value = book
  openingTimer = setTimeout(finishOpening, openingDuration + 80)
}

function finishOpening() {
  const book = opening.value
  if (!book || openingTimer === undefined) return
  clearTimeout(openingTimer)
  openingTimer = undefined
  emit('start', book)
  nextTick(() => { if (!props.starting) opening.value = null })
}

function move(step) {
  if (!props.books.length) return
  const next = (selectedIndex.value + step + props.books.length) % props.books.length
  choose(props.books[next])
}

async function moveWithKeyboard(step, event) {
  if (opening.value || props.starting) return
  const controls = event.target.closest('.wheel-book') ? wheel.value :
    event.target.closest('.carousel-dot') ? dots.value : null
  move(step)
  await nextTick()
  controls?.querySelector('[aria-current="true"]')?.focus({ preventScroll: true })
}

function beginSwipe(event) {
  ignoreClickUntil = 0
  touchStart = event.touches.length === 1 ? event.touches[0] : null
}

function endSwipe(event) {
  const end = event.changedTouches[0]
  if (!touchStart || !end) return
  const x = end.clientX - touchStart.clientX
  const y = end.clientY - touchStart.clientY
  touchStart = null
  if (Math.abs(x) < 40 || Math.abs(x) <= Math.abs(y) * 1.3) return
  ignoreClickUntil = Date.now() + 350
  move(x < 0 ? 1 : -1)
}

function suppressSwipeClick(event) {
  if (event.detail && Date.now() < ignoreClickUntil) event.stopPropagation()
}
</script>

<template>
  <section class="library-stage" aria-label="绘本轮播"
    @keydown.left.exact.prevent="moveWithKeyboard(-1, $event)" @keydown.right.exact.prevent="moveWithKeyboard(1, $event)">
    <div class="book-wheel-panel">
      <div ref="wheel" class="book-wheel" :style="{ '--wheel-open-duration': `${openingDuration}ms` }"
        @touchstart.passive="beginSwipe" @touchend.passive="endSwipe" @touchcancel="touchStart = null" @click.capture="suppressSwipeClick">
        <button
          v-for="(book, index) in books"
          :key="book.id"
          class="wheel-book"
          :class="{
            selected: offsetFor(index) === 0,
            'is-opening': opening?.id === book.id,
            'is-center': book.id === selectedId,
            'is-side': offsetFor(index) !== 0 && Math.abs(offsetFor(index)) <= visibleDistance,
            'is-hidden': Math.abs(offsetFor(index)) > visibleDistance,
          }"
          :style="styleFor(index)"
          type="button"
          :inert="Math.abs(offsetFor(index)) > visibleDistance || undefined"
          :aria-label="`${offsetFor(index) === 0 ? '阅读' : '选择'}《${book.title}》`"
          :aria-current="offsetFor(index) === 0 ? 'true' : undefined"
          :aria-disabled="Boolean(opening || starting)"
          @click="openBook(book, index)"
        >
          <span class="wheel-book-shell">
            <img class="book-shell" src="/assets/figma-prototype/book-shell.webp" alt="">
            <span class="wheel-paper-edge" aria-hidden="true"></span>
            <template v-if="opening?.id === book.id">
              <span class="wheel-page-block" aria-hidden="true"></span>
              <span class="wheel-turning-leaf" aria-hidden="true"></span>
            </template>
            <span class="wheel-cover" @animationend.self="finishOpening">
              <span class="wheel-cover-front"><img v-if="Math.abs(offsetFor(index)) <= visibleDistance" :loading="offsetFor(index) === 0 ? 'eager' : 'lazy'" :src="book.cover" :alt="`${book.title}封面`"></span>
              <span v-if="opening?.id === book.id" class="wheel-cover-back" aria-hidden="true"></span>
            </span>
          </span>
        </button>
      </div>
      <div ref="dots" class="carousel-dots" aria-label="绘本位置">
        <button
          v-for="book in books"
          :key="`dot-${book.id}`"
          class="carousel-dot"
          :class="{ active: book.id === selectedId }"
          type="button"
          :aria-label="`切换到《${book.title}》`"
          :aria-current="book.id === selectedId ? 'true' : undefined"
          @click="choose(book)"
        />
      </div>
      <div class="wheel-controls">
        <button class="round-button" type="button" aria-label="切换到上一本" @click="move(-1)"><span class="arrow-glyph" aria-hidden="true">‹</span></button>
        <button class="round-button" type="button" aria-label="切换到下一本" @click="move(1)"><span class="arrow-glyph" aria-hidden="true">›</span></button>
      </div>
    </div>
    <svg class="wheel-cover-clip-defs" aria-hidden="true" width="0" height="0">
      <defs>
        <clipPath id="zhiya-wheel-cover-clip" clipPathUnits="objectBoundingBox">
          <path id="zhiya-wheel-cover-clip-path" :d="coverClipPath" />
        </clipPath>
      </defs>
    </svg>
  </section>
</template>
