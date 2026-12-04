<script setup>
import { ref, watchPostEffect } from 'vue'

const props = defineProps({
  mode: { type: String, default: 'inline', validator: value => ['overlay', 'book', 'inline'].includes(value) },
  label: { type: String, default: '正在为你翻开故事……' },
  size: { type: String, validator: value => ['small', 'medium', 'large'].includes(value) },
  dismissible: Boolean,
})
const emit = defineEmits(['dismiss'])
const panel = ref(null)

watchPostEffect(() => {
  if (props.mode !== 'overlay' || !panel.value || panel.value.open) return
  // Native modality also keeps the background out of the keyboard focus order.
  if (panel.value.showModal) panel.value.showModal()
  else panel.value.setAttribute('open', '')
})
</script>

<template>
  <component :is="mode === 'overlay' ? 'dialog' : 'div'" ref="panel"
    class="yaya-loading" :class="`yaya-loading--${mode}`" :data-size="size" :aria-label="mode === 'overlay' ? label : undefined"
    @cancel.prevent="dismissible && emit('dismiss')">
    <div class="yaya-loading__status" role="status">
      <div class="yaya-loading__art" aria-hidden="true">
        <div class="yaya-loading__scene">
          <div class="yaya-loading__poses">
            <i class="yaya-face yaya-face--wait" /><i class="yaya-face yaya-face--blink" />
            <i class="yaya-face yaya-face--happy" /><i class="yaya-face yaya-face--excited" />
          </div>
          <svg class="yaya-loading__book" viewBox="0 0 640 400" focusable="false">
            <image href="../assets/yaya-loading-book.webp" x="0" y="240" width="640" height="160" />
            <path d="M330 343 Q361 304 453 302 Q405 293 375 303 Q345 314 330 343Z" fill="#fff4ce" stroke="#c6a25e" stroke-width="1.3" />
          </svg>
          <i class="yaya-loading__drift" />
        </div>
      </div>
      <span class="yaya-loading__label">{{ label }}</span>
      <span class="yaya-loading__rhythm" aria-hidden="true"><i /><i /><i /></span>
    </div>
    <button v-if="dismissible && mode === 'overlay'" type="button" class="secondary yaya-loading__dismiss" @click="emit('dismiss')">查看任务进度</button>
  </component>
</template>

<style scoped>
.yaya-loading { box-sizing: border-box; color: #364b31; }
.yaya-loading__status { display: flex; flex-direction: column; align-items: center; gap: .65rem; }
/* The book stays still as all four complete portraits share one registration and scale. */
.yaya-loading__art {
  position: relative; flex: none; width: min(100%, 17rem); aspect-ratio: 8 / 5; overflow: hidden;
}
.yaya-loading__scene { position: absolute; inset: 0; }
.yaya-loading__poses {
  position: absolute; isolation: isolate; left: 30.46875%; top: 0; width: 41.25%; aspect-ratio: 448 / 608;
}
.yaya-face {
  position: absolute; inset: 0; background: url('../assets/yaya-reading-loader.webp') 0 0 / 200% 200% no-repeat;
  mix-blend-mode: plus-lighter; opacity: 0; animation: yaya-wait 6s ease-in-out infinite;
}
.yaya-face--blink { background-position: 100% 0; animation-name: yaya-blink; }
.yaya-face--happy { background-position: 0 100%; animation-name: yaya-happy; }
.yaya-face--excited { background-position: 100% 100%; animation-name: yaya-excited; }
@keyframes yaya-wait { 0%, 30%, 37%, 39%, 96%, 100% { opacity: 1; } 32%, 35%, 43%, 91% { opacity: 0; } }
@keyframes yaya-blink { 0%, 30%, 37%, 100% { opacity: 0; } 32%, 35% { opacity: 1; } }
@keyframes yaya-happy { 0%, 39%, 73%, 100% { opacity: 0; } 43%, 68% { opacity: 1; } }
@keyframes yaya-excited { 0%, 68%, 96%, 100% { opacity: 0; } 73%, 91% { opacity: 1; } }
.yaya-loading__book { position: absolute; inset: 0; width: 100%; height: 100%; }
.yaya-loading__book path { transform-origin: 330px 343px; animation: yaya-page 6s ease-in-out infinite; }
@keyframes yaya-page {
  0%, 41%, 74%, 100% { opacity: 0; transform: scaleX(1); }
  47% { opacity: .9; transform: scaleX(.86) skewY(-3deg); }
  65%, 73% { opacity: 0; transform: scaleX(-.65); }
}
.yaya-loading__drift, .yaya-loading__rhythm i {
  display: block; width: 13px; height: 8px; border-radius: 80% 0 80% 0; background: #799851;
}
.yaya-loading__drift {
  position: absolute; top: 43%; right: 19%; opacity: .55; width: 3%; height: 3%;
  animation: yaya-leaf 4s ease-in-out infinite alternate;
}
@keyframes yaya-leaf { to { transform: translate(5px, -4px) rotate(12deg); } }
.yaya-loading__rhythm { display: flex; align-items: center; gap: 9px; }
.yaya-loading__rhythm i { animation: yaya-light 1.8s ease-in-out infinite; }
.yaya-loading__rhythm i:nth-child(2) { animation-delay: .23s; }
.yaya-loading__rhythm i:nth-child(3) { animation-delay: .46s; }
@keyframes yaya-light { 0%, 65%, 100% { opacity: .3; } 30% { opacity: 1; } }
.yaya-loading__label { font: 650 clamp(1rem, 2.3vw, 1.6rem)/1.5 var(--font-story, serif); text-wrap: balance; }
.yaya-loading--overlay {
  position: fixed; inset: 0; padding: max(1.5rem, env(safe-area-inset-top)) 1rem;
  width: 100%; height: 100%; max-width: none; max-height: none; margin: 0; border: 0;
  overflow: auto; text-align: center; background: radial-gradient(ellipse at 50% 43%, #fffdf4, #faf4e5 80%);
}
.yaya-loading--overlay[open] { display: flex; flex-direction: column; align-items: center; justify-content: safe center; gap: 1.25rem; }
.yaya-loading--overlay::backdrop { background: #faf4e5; }
.yaya-loading--overlay .yaya-loading__status { width: 100%; gap: 1rem; }
.yaya-loading--overlay .yaya-loading__art { width: min(86vw, 29rem, 82vh); }
.yaya-loading--book { padding: 1.3rem .8rem; text-align: center; }
.yaya-loading--inline .yaya-loading__status { flex-direction: row; gap: .45rem; }
.yaya-loading--inline .yaya-loading__art { width: 4rem; aspect-ratio: 1; }
.yaya-loading--inline .yaya-loading__scene { inset: 0 -30%; }
.yaya-loading--inline .yaya-loading__label { font: inherit; }
.yaya-loading--inline .yaya-loading__rhythm { display: none; }
.yaya-loading[data-size="small"] .yaya-loading__art { width: min(100%, 4rem); }
.yaya-loading[data-size="medium"] .yaya-loading__art { width: min(100%, 12rem); }
.yaya-loading[data-size="large"] .yaya-loading__art { width: min(100%, 29rem); }
@media (prefers-reduced-motion: reduce) {
  .yaya-face, .yaya-loading__book path, .yaya-loading__drift, .yaya-loading__rhythm i { animation: none; }
  .yaya-face--wait { opacity: 1; }
  .yaya-loading__book path { opacity: 0; }
}
</style>
