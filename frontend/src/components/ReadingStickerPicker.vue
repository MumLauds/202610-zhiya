<script setup>
import { nextTick, ref, watch } from 'vue'
import { childStickers } from '../data/readingStickers'
import ReadingSticker from './ReadingSticker.vue'
const props = defineProps({ disabled: Boolean })
const emit = defineEmits(['select'])
const open = ref(false)
const trigger = ref(null)
function close() {
  open.value = false
  nextTick(() => trigger.value?.focus())
}
function select(code) {
  close()
  emit('select', code)
}
watch(() => props.disabled, disabled => { if (disabled) open.value = false })
</script>
<template>
  <div class="feelings" @keydown.esc.stop="close" @focusout="!$event.currentTarget.contains($event.relatedTarget) && (open = false)">
    <button ref="trigger" class="feelings-toggle" type="button" :disabled="disabled" :aria-expanded="open"
        aria-label="选择共读表情" @click="open = !open">☺ 表情</button>
    <div v-if="open" class="feelings-panel" role="group" aria-label="共读表情">
      <button v-for="sticker in childStickers" :key="sticker.code" type="button" :aria-label="'发送' + sticker.label + '表情'"
          @click="select(sticker.code)"><ReadingSticker :sticker="sticker" /><span>{{ sticker.label }}</span></button>
    </div>
  </div>
</template>
<style scoped>
.feelings { position: relative; width: fit-content; }
.feelings-toggle, .feelings-panel button { color: #36563d; cursor: pointer; background: #faf7ec; }
.feelings-toggle { border: 1px solid #d9dfce; border-radius: 14px; padding: .35rem .7rem; font: inherit; }
.feelings-panel { position: absolute; z-index: 6; bottom: calc(100% + 4px); left: 0; width: min(280px, 75vw); display: grid; grid-template-columns: repeat(5, 1fr); padding: 6px; background: #fffcf5; border: 1px solid #d9dfce; border-radius: 14px; box-shadow: 0 5px 20px #35482926; }
.feelings-panel button { display: grid; justify-items: center; border: 0; border-radius: 8px; padding: 3px; font: inherit; font-size: .75rem; }
.feelings-panel :deep(small) { display: none; }
.feelings-panel button:hover { background: #e7efd9; }
.feelings-panel :deep(.reading-sticker) { width: 2.2rem; height: 2.2rem; line-height: 2.2rem; }
</style>
