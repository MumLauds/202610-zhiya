<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { isYayaTimeout } from '../data/readingQuestions'

const props = defineProps({
  events: { type: Array, required: true },
  visitKey: { type: [String, Number], default: '' },
  openingId: { type: Number, default: undefined },
})
const log = ref(null)
const messages = computed(() => props.events.flatMap((event) => {
  const key = event.interactionEventId
  if (event.eventType === 'ANSWER') {
    return [
      event.inputText && { key: `${key}-child`, child: true, text: event.inputText },
      event.replyText && !isYayaTimeout(event) && { key, text: event.replyText },
    ].filter(Boolean)
  }
  if (event.eventType === 'ASK') {
    return [
      event.inputText && { key: `${key}-child`, child: true, text: event.inputText },
      event.outputText && !isYayaTimeout(event) && { key, text: event.outputText },
    ].filter(Boolean)
  }
  return ['QUESTION', 'FEEDBACK'].includes(event.eventType)
    && event.feedback !== 'SKIPPED' && event.strategyType !== 'SKIP'
    && !isYayaTimeout(event) && event.outputText?.trim() ? [{ key, text: event.outputText }] : []
}))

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
      <span class="reader-speaker">{{ message.child ? '孩子：' : '芽芽：' }}</span>
      <p>{{ message.text }}</p>
    </li>
  </ol>
</template>

<style scoped>
.reader-conversation {
  display: grid;
  gap: 10px;
  max-height: clamp(130px, 26vh, 265px);
  margin: 0;
  padding: 8px;
  border: 1px solid #e6decf;
  border-radius: 22px;
  background: #fbf7ee;
  overflow-x: hidden;
  overflow-y: auto;
  list-style: none;
  scrollbar-width: thin;
  scrollbar-color: #b9c4af transparent;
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
