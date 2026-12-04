<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import ReadingSticker from './ReadingSticker.vue'
import { assistantStickers, childStickers } from '../data/readingStickers'
import { isYayaTimeout } from '../data/readingQuestions'

const props = defineProps({
  events: { type: Array, required: true },
  pending: { type: Array, default: () => [] },
  visitKey: { type: [String, Number], default: '' },
  openingId: { type: Number, default: undefined },
})
const log = ref(null)
function childMessages(segments, key) {
  const bubbles = []
  for (const [index, segment] of segments.entries()) {
    if (segment.type === 'text') bubbles.push({ key: `${key}-child-${index}`, child: true, text: segment.text })
    else if (segment.type === 'sticker' && Object.hasOwn(childStickers, segment.sticker_code)) {
      const sticker = childStickers[segment.sticker_code]
      if (segment.sameMessage && bubbles.length) bubbles.at(-1).sticker = sticker
      else bubbles.push({ key: `${key}-child-${index}`, child: true, sticker })
    }
  }
  return bubbles
}
const messages = computed(() => props.events.flatMap((event) => {
  const key = event.interactionEventId
  if (event.eventType === 'ASK' && event.source === 'DEVICE') {
    return [{ key, text: ['设备提问：' + (event.inputText || ''), event.outputText || ''].filter(Boolean).join('\n'), device: true }]
  }
  if (event.eventType === 'ANSWER' || event.eventType === 'ASK') {
    const parts = event.segments ?? (event.inputText ? [{ type: 'text', text: event.inputText }] : [])
    const child = childMessages(parts, key)
    const reply = event.eventType === 'ASK' ? event.outputText : event.replyText
    if (reply && !isYayaTimeout(event)) child.push({ key, text: reply, sticker: assistantStickers[event.sticker_code] })
    return child
  }
  return ['QUESTION', 'FEEDBACK'].includes(event.eventType)
    && event.feedback !== 'SKIPPED' && event.strategyType !== 'SKIP'
    && !isYayaTimeout(event) && event.outputText?.trim() ? [{ key, text: event.outputText }] : []
}).concat(childMessages(props.pending, 'pending')))

onMounted(() => { if (log.value) log.value.scrollTop = log.value.scrollHeight })
watch([messages, () => props.visitKey], async ([, visit], [, previousVisit]) => {
  const node = log.value
  if (!node) return
  const pinned = node.scrollHeight - node.scrollTop - node.clientHeight < 32
  if (visit !== previousVisit || pinned) {
    // Scroll after Vue has inserted the new message. The rest of the page stays still.
    await nextTick()
    if (log.value === node) node.scrollTop = node.scrollHeight
  }
})
</script>

<template>
  <ol ref="log" class="reader-conversation" aria-label="本次读到这一页时的对话" role="log"
      aria-live="polite" :tabindex="messages.length ? 0 : undefined">
    <li v-for="message in messages" :key="message.key"
        :class="{ 'reader-conversation-child': message.child, 'reader-conversation-opening': openingId != null && message.key === openingId }">
      <span class="reader-speaker">{{ message.device ? '设备：' : message.child ? '孩子：' : '芽芽：' }}</span>
      <p>{{ message.text }}<ReadingSticker v-if="message.sticker" :sticker="message.sticker" /></p>
    </li>
  </ol>
</template>

<style scoped>
.reader-conversation {
  display: grid;
  gap: 10px;
  max-height: clamp(130px, 26vh, 265px);
  margin: 0;
  padding: 2px 4px 2px 0;
  overflow-x: hidden;
  overflow-y: auto;
  list-style: none;
  overflow-anchor: none;
}
.reader-conversation:empty { display: none; }
.reader-conversation:focus { outline: none; }
.reader-conversation:focus-visible { outline: 2px solid #65846b; outline-offset: 2px; }
.reader-conversation li { display: flex; align-items: flex-start; }
.reader-conversation .reader-conversation-child { justify-content: flex-end; }
.reader-conversation li:not(.reader-conversation-child) + li:not(.reader-conversation-child) { margin-top: -5px; }
.reader-conversation p {
  width: fit-content;
  max-width: 88%;
  min-width: 0;
  margin: 0;
  padding: 8px 12px;
  border-radius: 16px;
  background: #e6edde;
  color: #294b36;
  font-size: clamp(.91rem, 1.14vw, 1.08rem);
  font-weight: 400;
  line-height: 1.6;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}
.reader-conversation-child p { background: #f5e8d5; color: #604731; }
.reader-conversation-opening p { background: #e0ead8; }
.reader-speaker { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); }
</style>
