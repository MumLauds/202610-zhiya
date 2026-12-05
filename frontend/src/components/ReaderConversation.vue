<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import ProfileAvatar from './ProfileAvatar.vue'
import ReadingSticker from './ReadingSticker.vue'
import OnboardingReadingTip from './onboarding/OnboardingReadingTip.vue'
import { assistantStickers, childStickers } from '../data/readingStickers'
import { yayaExpression } from '../data/yayaExpressions'
import { replyText, voiceSource } from '../composables/useConversationReplies'

const props = defineProps({
  events: { type: Array, required: true },
  pending: { type: Array, default: () => [] },
  visitKey: { type: [String, Number], default: '' },
  openingId: Number,
  childAvatar: String,
  childNickname: String,
  replies: Object,
  voiceEnabled: Boolean,
  retryDisabled: Boolean,
  guideSession: Object,
})
const emit = defineEmits(['retry'])
const log = ref(null)
const unread = ref(false)
const neutralAvatar = yayaExpression()
const staticAvatar = '/assets/mascot/yaya-reader.webp'
let pinned = true
let observer

function childMessages(segments, key, live) {
  const bubbles = []
  const occurrences = new Map()
  for (const segment of segments) {
    const sticker = segment.type === 'sticker' ? childStickers[segment.sticker_code] : undefined
    if (sticker && segment.sameMessage && bubbles.length) {
      bubbles.at(-1).sticker = sticker
      continue
    }
    if (segment.type !== 'text' && !sticker) continue
    const value = segment.text ?? segment.sticker_code
    const count = (occurrences.get(value) || 0) + 1
    occurrences.set(value, count)
    bubbles.push({ key: `${key}-child-${value}-${count}`, child: true, text: segment.text, sticker, live })
  }
  return bubbles
}

const messages = computed(() => {
  const rows = []
  const turn = props.replies?.turn.value
  for (const event of props.events) {
    if (props.replies?.expectedEvent(event)) continue
    const id = event.interactionEventId
    if (event.eventType === 'ASK' && event.source === 'DEVICE') {
      const question = event.inputText ? `设备提问：${event.inputText}` : ''
      rows.push({ key: id, id, device: true, text: [question, event.outputText].filter(Boolean).join('\n') })
      continue
    }
    const entry = props.replies?.entries.get(id)
    const key = entry?.key ?? id
    const text = replyText(event)
    const live = Boolean(entry?.fresh)
    if (['ANSWER', 'ASK'].includes(event.eventType)) {
      const parts = event.segments ?? (event.inputText ? [{ type: 'text', text: event.inputText }] : [])
      rows.push(...childMessages(parts, key, live))
    } else if (!['QUESTION', 'FEEDBACK'].includes(event.eventType)
        || event.feedback === 'SKIPPED' || event.strategyType === 'SKIP') continue
    if (text?.trim() || entry?.state === 'failed' || entry?.waiting) rows.push({
      key, id, text, event, entry, live, waiting: entry?.waiting, failed: entry?.state === 'failed',
      voice: props.voiceEnabled && voiceSource(event), sticker: assistantStickers[event.sticker_code],
      avatar: yayaExpression(event.emotion),
    })
  }
  if (turn) {
    rows.push(...childMessages(turn.parts ?? [], turn.key, true))
    rows.push({ key: turn.key, live: true, waiting: turn.state === 'waiting_text', failed: turn.state === 'failed' })
  } else {
    rows.push(...childMessages(props.pending, 'pending'))
  }
  return rows
})
const guidedQuestion = computed(() => props.guideSession && messages.value.findLast(message =>
  message.text?.trim() && !message.waiting && !message.failed &&
  ['QUESTION', 'FEEDBACK'].includes(message.event?.eventType) && message.event.strategyType !== 'SAFETY_BLOCK'))

function follow() {
  if (log.value) log.value.scrollTop = log.value.scrollHeight
  unread.value = false
}
function handleScroll() {
  const node = log.value
  if (!node) return
  pinned = node.scrollHeight - node.scrollTop - node.clientHeight < 32
  if (pinned) unread.value = false
}
function trackRows() {
  observer?.disconnect()
  if (observer && log.value) for (const row of log.value.children) observer.observe(row)
}
onMounted(() => {
  if (typeof ResizeObserver !== 'undefined') observer = new ResizeObserver(() => { if (pinned) follow() })
  follow()
  trackRows()
})
onBeforeUnmount(() => observer?.disconnect())
watch([messages, () => props.visitKey], async ([rows, visit], [previousRows, previousVisit]) => {
  if (visit !== previousVisit) pinned = true
  if (!pinned && (rows.at(-1)?.key !== previousRows.at(-1)?.key
      || (previousRows.at(-1)?.waiting && !rows.at(-1)?.waiting))) unread.value = true
  await nextTick()
  if (pinned) follow()
  trackRows()
})

function playing(message) {
  return props.replies?.playingKey.value === message.key
}
function duration(seconds) {
  const total = Math.ceil(seconds)
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
}
function voiceLabel(message) {
  if (message.entry?.state === 'text_only') return '语音暂不可用，点击重试'
  if (message.entry?.state === 'preparing_audio') return '准备语音…'
  if (playing(message)) return '暂停播放'
  if (message.event.eventType === 'ASK') return '播放故事回答'
  return message.event.eventType === 'ANSWER' ? '播放芽芽的回应' : '播放回答音频'
}

function restoreAvatar({ currentTarget: image }) {
  if (image.getAttribute('src') === staticAvatar) return
  const fallback = image.dataset.emotion === 'neutral' ? staticAvatar : neutralAvatar.url
  image.dataset.emotion = neutralAvatar.emotion
  image.src = fallback
}
</script>

<template>
  <div v-if="messages.length" class="reader-conversation-wrap">
    <ol ref="log" class="reader-conversation" aria-label="本次读到这一页时的对话" role="log"
        aria-live="polite" tabindex="0" @scroll.passive="handleScroll">
      <li v-for="message in messages" :key="message.key" class="reader-message"
          :class="{ 'reader-conversation-child': message.child, 'reader-conversation-opening': openingId != null && message.id === openingId,
                    'reader-message-live': message.live, 'reader-message-device': message.device }">
        <span v-if="message.device" class="reader-message-avatar reader-device-avatar" aria-hidden="true">
          <svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round">
            <rect x="5" y="5" width="14" height="11" rx="2" /><path d="M8 20h8m-4-4v4m-3-9h.01m6 0h.01" />
          </svg>
        </span>
        <ProfileAvatar v-else-if="message.child" class="reader-message-avatar reader-child-avatar" kind="child"
                       :avatar="childAvatar" :nickname="childNickname || '我'" />
        <img v-else class="reader-message-avatar reader-yaya-avatar" :key="(message.avatar ?? neutralAvatar).emotion"
             :src="(message.avatar ?? neutralAvatar).url" :data-emotion="(message.avatar ?? neutralAvatar).emotion"
             alt="" @error="restoreAvatar">
        <div class="reader-message-content">
          <span class="reader-speaker">{{ message.device ? '设备' : message.child ? '我' : '芽芽' }}</span>
          <div v-if="message.waiting" class="reader-waiting" role="status" aria-label="芽芽正在准备回复">
            <i></i><i></i><i></i>
          </div>
          <div v-else class="reader-message-body" :class="{ 'reader-message-expand': message.entry?.fresh }">
            <div>
              <p v-if="message.failed" class="reader-chat-failed">
                芽芽暂时没能回复。
                <button v-if="!message.event || message === messages.at(-1)" class="text-button question-retry" type="button" :disabled="retryDisabled"
                        @click="emit('retry', message.event)">再试一次</button>
              </p>
              <button v-if="message.voice" class="reader-voice-bar" type="button" :aria-label="voiceLabel(message)"
                      :aria-pressed="playing(message)" :disabled="message.entry?.state === 'preparing_audio'"
                      @click="replies.play(message.event, { retry: message.entry?.state === 'text_only' })">
                <span aria-hidden="true">{{ message.entry?.state === 'text_only' ? '↻' : playing(message) ? 'Ⅱ' : '▶' }}</span>
                <span v-if="message.entry?.state !== 'text_only'" class="reader-voice-bars" :class="{ moving: playing(message) }" aria-hidden="true">
                  <i v-for="(height, notch) in [5, 10, 15, 8, 19, 13, 7, 12, 5]" :key="notch"
                     :style="{ '--bar-height': height + 'px', '--bar-delay': notch * 55 + 'ms' }"></i>
                </span>
                <span v-if="message.entry?.state === 'text_only' || message.entry?.state === 'preparing_audio'">{{ voiceLabel(message) }}</span>
                <span v-else-if="message.entry?.duration">{{ duration(message.entry.duration) }}</span>
                <span v-else>点击播放</span>
              </button>
              <p v-if="message.text || message.sticker" :data-guide="message === guidedQuestion ? 'reader-yaya-question' : undefined">{{ message.text }}<ReadingSticker v-if="message.sticker" :sticker="message.sticker" /></p>
            </div>
          </div>
          <OnboardingReadingTip v-if="message === guidedQuestion" :session="guideSession" :index="0" />
        </div>
      </li>
    </ol>
    <button v-if="unread" class="reader-unread" type="button" @click="pinned = true; follow()">有新消息 ↓</button>
  </div>
</template>

<style scoped>
.reader-conversation-wrap { position: relative; min-width: 0; }
.reader-conversation {
  --chat-enter: 180ms;
  --chat-expand: 230ms;
  --chat-ease: cubic-bezier(.2,.8,.2,1);
  display: grid;
  gap: 13px;
  max-height: clamp(145px, 38dvh, 370px);
  margin: 0;
  padding: 3px 4px;
  overflow-x: hidden;
  overflow-y: auto;
  overscroll-behavior: contain;
  list-style: none;
  overflow-anchor: none;
}
.reader-conversation:focus-visible { outline: 2px solid #65846b; outline-offset: 2px; }
.reader-message { display: flex; align-items: flex-start; gap: 8px; }
.reader-conversation-child { flex-direction: row-reverse; }
.reader-message-avatar {
  flex: none;
  width: clamp(30px, 4vw, 41px);
  aspect-ratio: 1;
  object-fit: contain;
  border-radius: 50%;
  background: #f2ecd7;
}
.reader-child-avatar { color: #624930; background: #f4e4cd; font-weight: 700; }
.reader-yaya-avatar { animation: yaya-avatar-in 170ms ease-out; }
@keyframes yaya-avatar-in { from { opacity: .65; transform: scale(.96); } }
.reader-device-avatar { display: grid; place-items: center; color: #596653; background: #eeeade; }
.reader-message-content { display: grid; justify-items: start; min-width: 0; max-width: calc(100% - 42px); gap: 3px; }
.reader-conversation-child .reader-message-content { justify-items: end; }
.reader-speaker { padding-inline: 2px; color: #614731; font-size: .78rem; font-weight: 700; }
.reader-message-body { min-width: 0; max-width: 100%; }
.reader-message-body > div { display: grid; gap: 5px; justify-items: start; }
.reader-conversation-child .reader-message-body > div { justify-items: end; }
.reader-message p {
  width: fit-content;
  max-width: 100%;
  margin: 0;
  padding: 8px 12px;
  border-radius: 4px 16px 16px 16px;
  background: #e5eedc;
  color: #294b36;
  font-size: clamp(.91rem, 1.14vw, 1.08rem);
  line-height: 1.6;
  overflow-wrap: anywhere;
  white-space: pre-wrap;
}
.reader-conversation-child p { border-radius: 16px 4px 16px 16px; background: #f7e8d2; color: #604731; }
.reader-conversation-opening p { background: #e0ead8; }
.reader-message-device p { color: #465344; background: #eeeade; }
.reader-waiting { display: flex; align-items: center; gap: 5px; height: 35px; padding-inline: 13px; border-radius: 4px 17px 17px 17px; background: #e5eedc; }
.reader-waiting i { width: 7px; height: 7px; border-radius: 50%; background: #487253; animation: reader-dot 1080ms ease-in-out infinite; }
.reader-waiting i:nth-child(2) { animation-delay: 120ms; }
.reader-waiting i:nth-child(3) { animation-delay: 240ms; }
.reader-voice-bar {
  display: flex;
  align-items: center;
  gap: 9px;
  max-width: 100%;
  min-height: 44px;
  padding: 5px 11px;
  border: 0;
  border-radius: 999px;
  background: #e2ecd7;
  color: #29543a;
  font-size: .83rem;
  text-align: start;
  transition: background-color 100ms ease;
}
.reader-voice-bar:active, .reader-voice-bar[aria-pressed="true"] { background: #d3e5c6; }
.reader-voice-bars { display: flex; flex: none; align-items: center; gap: 2px; }
.reader-voice-bars i { width: 3px; height: var(--bar-height); border-radius: 99px; background: currentColor; }
.reader-voice-bars.moving i { animation: reader-wave 650ms ease-in-out var(--bar-delay) infinite alternate; }
.reader-chat-failed button { color: inherit; }
.reader-unread { position: absolute; right: 4px; bottom: 3px; min-height: 34px; padding: 3px 9px; border: 1px solid #a2b798; border-radius: 999px; color: #244b35; background: #fffdf6; }
.reader-message-live { animation: reader-enter var(--chat-enter) var(--chat-ease) both; }
.reader-message-expand { display: grid; animation: reader-expand var(--chat-expand) var(--chat-ease) both; }
.reader-message-expand > div { min-height: 0; overflow: clip; }
@keyframes reader-enter { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }
@keyframes reader-dot { 0%, 75%, 100% { transform: none; opacity: .45; } 35% { transform: translateY(-3px); opacity: 1; } }
@keyframes reader-expand { from { grid-template-rows: 0fr; opacity: .4; } to { grid-template-rows: 1fr; opacity: 1; } }
@keyframes reader-wave { from { transform: scaleY(.54); } to { transform: scaleY(1); } }
@media (prefers-reduced-motion: reduce) {
  .reader-conversation *, .reader-message-live { animation: none !important; transition: none; }
}
</style>
