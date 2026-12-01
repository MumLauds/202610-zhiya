<script setup>
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { vModalFocus } from '../components/modalFocus'
import { approvedBranchesAt } from '../data/readingBranches'
import FlipBook from '../components/FlipBook.vue'
import YayaAvatar from '../components/YayaAvatar.vue'
import ReaderConversation from '../components/ReaderConversation.vue'
import { synthesize, transcribe } from '../api/voice'
import { describeApiError } from '../api/client'
import { readingProfileKey, recordPlanActivity } from '../data/readingPlan'
import { canContinueStory } from '../data/readingProgress'
import { canPlayYayaReply, describeYayaReceipt, holdsYayaPrompt, isYayaTimeout, latestReadingQuestion, pastVisitEvents, timedOutReadingTurn } from '../data/readingQuestions'
import { useYayaReplyProgress } from '../components/useYayaReplyProgress'

const props = defineProps({
  book: { type: Object, default: null },
  session: { type: Object, default: null },
  events: { type: Array, default: () => [] },
  report: { type: Object, default: null },
  loading: { type: Boolean, default: false },
  childSetup: Boolean,
  canRetryLoad: { type: Boolean, default: false },
  authenticated: { type: Boolean, default: false },
  accountId: { type: Number, default: null },
  syncRequired: { type: Boolean, default: false },
  requestGuidance: { type: Function, default: async () => false },
  submitAnswer: { type: Function, default: async () => false },
  askQuestion: { type: Function, default: async () => false },
  chooseBranch: { type: Function, default: async () => false },
  recordPage: { type: Function, required: true },
  completeReading: { type: Function, required: true },
  refreshReading: { type: Function, required: true },
  availableBooks: { type: Array, default: () => [] },
  enterChildModeAction: { type: Function, default: async () => false },
})

const emit = defineEmits(['back', 'library', 'retry-start', 'retry-load', 'continue-story'])
const flipBook = ref(null)
const completionOpen = ref(false)
const completionDialog = ref(null)
let endPromptSession = null
const pageIndex = ref(0)
const turnBusy = ref(false)
const edgeTurnBusy = ref(false)
const audioStatus = ref('idle')
const avatarMedia = shallowRef(null)
const previewSpeaking = ref(false)
const isPageNarration = ref(false)
const audioMessage = ref('')
const replyAudioMessage = ref('')
const autoplayKey = 'zhiya.reader.autoplay-replies'
const autoplayReplies = ref(true)
try { autoplayReplies.value = localStorage.getItem(autoplayKey) !== 'off' } catch { /* Keep the in-memory default. */ }
const childModeOpen = ref(false)
const childModeBusy = ref(false)
const childMinutes = ref(10)
const childAllowedVersions = ref([])
const interactionBusy = ref(false)
const pendingGuidanceKey = ref('')
const guidanceError = ref('')
const autoGuidanceKey = ref('')
const previewAnswer = ref('')
const voiceOpen = ref(false)
const voiceState = ref('idle')
const voiceError = ref('')
const childAnswerDraft = ref(null)
const storyQuestionDraft = ref(null)
const transcript = computed({
  get: () => voiceOpen.value ? storyQuestionDraft.value : childAnswerDraft.value,
  set(value) {
    const draft = voiceOpen.value ? storyQuestionDraft : childAnswerDraft
    draft.value = value
  },
})
const transcriptEditor = ref(null)
let recorder = null
let recordingStream = null
let submitRecording = false
let voiceGeneration = 0
let recognitionRequest = null
let audio = null
let audioSource = ''
let automaticReply = false
let audioGeneration = 0
let speechRequest = null
let pageNarrationSession = null
let preparedPageAudio = null

const readingKey = computed(() => props.authenticated && !props.session?.preview
  ? readingProfileKey(props.accountId, props.session?.childProfileId) : null)
const activeReadingKey = computed(() => !props.loading && !props.syncRequired && props.session?.status === 'IN_PROGRESS'
  ? readingKey.value : null)
watch(activeReadingKey, (key, _, onCleanup) => {
  if (!key) return
  let started = document.hidden ? null : Date.now()
  function checkpoint() {
    const now = Date.now()
    if (started !== null) recordPlanActivity(key, now, Math.max(0, Math.min(now - started, 6000)))
    started = document.hidden ? null : now
  }
  const timer = setInterval(checkpoint, 5000)
  document.addEventListener('visibilitychange', checkpoint)
  onCleanup(() => {
    checkpoint()
    clearInterval(timer)
    document.removeEventListener('visibilitychange', checkpoint)
  })
}, { immediate: true })
const reviewingHistory = computed(() => ['FINISHED', 'INTERRUPTED'].includes(props.session?.status))
const pagesByNumber = computed(() => new Map((props.book?.pages || []).map(page => [page.pageNumber, page])))
const visitedPages = computed(() => {
  const visits = props.session?.visitedPageNumbers || []
  if (visits.length) return visits.map(number => pagesByNumber.value.get(number)).filter(Boolean)
  const current = pagesByNumber.value.get(props.session?.currentPage) || props.book?.pages?.[0]
  return current ? [current] : []
})
const progressIndex = computed(() => Math.max(0, visitedPages.value.length - 1))
const readerPages = computed(() => {
  const pages = visitedPages.value
  const next = pagesByNumber.value.get(pages.at(-1)?.defaultNextPageNumber)
  return props.session?.status === 'IN_PROGRESS' && next ? [...pages, next] : pages
})
const currentPage = computed(() => readerPages.value[pageIndex.value] || readerPages.value[0] || null)
const pageGuidanceKey = computed(() => `${props.session?.readingSessionId}:${pageIndex.value}:${currentPage.value?.pageNumber}`)
const guidanceLoading = computed(() => pendingGuidanceKey.value === pageGuidanceKey.value)
const rereading = computed(() => pageIndex.value !== progressIndex.value)
const pageEvents = computed(() => {
  const events = props.events || []
  const page = currentPage.value?.pageNumber
  const matchingPage = events.filter(event => event.pageNumber === page)
  if (props.session?.mode === 'CHILD_SOLO') return matchingPage
  const isArrival = event => ['STARTED', 'PAGE_CHANGED', 'BRANCH_CHOSEN'].includes(event.eventType)
  if (!reviewingHistory.value && !rereading.value) {
    const arrival = events.findLast(isArrival)
    return arrival ? matchingPage.filter(event => event.interactionEventId >= arrival.interactionEventId) : matchingPage
  }
  if (props.session?.mode !== 'PARENT_CHILD' || props.session.preview) return matchingPage

  const visits = props.session.visitedPageNumbers || []
  return pastVisitEvents(events, props.session, page, visitedPages.value.length === visits.length ? pageIndex.value : null)
})
const storyAnswer = computed(() => pageEvents.value.findLast(event => event.eventType === 'ASK' && event.outputText))
const latestGuidanceEvent = computed(() => pageEvents.value.findLast(event => ['QUESTION', 'FEEDBACK'].includes(event.eventType)))
const guidanceQuestion = computed(() => pageEvents.value.findLast((event) => (
  ['QUESTION', 'FEEDBACK'].includes(event.eventType)
  && (!event.feedback || ['UNDERSTOOD', 'NOT_UNDERSTOOD'].includes(event.feedback))
  && typeof event.outputText === 'string'
  && event.outputText.trim()
  && !['SKIP', 'SAFETY_BLOCK'].includes(event.strategyType)
)))
const questionSkipped = computed(() => latestGuidanceEvent.value?.feedback === 'SKIPPED')
const questionBlocked = computed(() => latestGuidanceEvent.value?.strategyType === 'SAFETY_BLOCK')
const savedAnswer = computed(() => pageEvents.value.findLast(event => event.eventType === 'ANSWER'))
const answerStatus = computed(() => describeYayaReceipt(savedAnswer.value?.agentReceipt))
const showParentFollowup = computed(() => props.authenticated && !props.session?.preview && props.session?.mode !== 'CHILD_SOLO')
const currentQuestion = computed(() => showParentFollowup.value
  ? latestReadingQuestion(pageEvents.value, guidanceQuestion.value) : guidanceQuestion.value)
const quietAnswer = computed(() => holdsYayaPrompt(savedAnswer.value, currentQuestion.value))
const answerViewKey = pageGuidanceKey
const pendingAnswerView = shallowRef(null)
const replyProgress = useYayaReplyProgress()
const replyProgressMessage = replyProgress.message
const retryableAnswer = computed(() => props.authenticated && props.session?.mode === 'PARENT_CHILD'
  && props.session.status === 'IN_PROGRESS' && !props.syncRequired && !props.loading && !rereading.value
  && !pendingAnswerView.value
  ? timedOutReadingTurn(props.events.at(-1), currentPage.value?.pageNumber) : null)
const answerPending = computed(() => pendingAnswerView.value?.view === answerViewKey.value
  && !pendingAnswerView.value.isStoryQuestion)
const lastChildTurn = computed(() => pageEvents.value.findLast(event => ['ANSWER', 'ASK'].includes(event.eventType)))
const lastOpening = computed(() => pageEvents.value.findLast(event => event.eventType === 'QUESTION' && event.outputText?.trim()))
const unansweredOpening = computed(() => lastOpening.value
  && (!lastChildTurn.value || lastChildTurn.value.interactionEventId < lastOpening.value.interactionEventId)
  ? lastOpening.value : null)
const highlightedOpening = computed(() => !questionSkipped.value && !questionBlocked.value
  && currentQuestion.value?.interactionEventId === unansweredOpening.value?.interactionEventId
  ? unansweredOpening.value?.interactionEventId : undefined)
const conversationEvents = computed(() => {
  if (props.session?.preview) return [
    { interactionEventId: 'preview-question', eventType: 'QUESTION', outputText: currentPage.value?.question },
    ...(previewAnswer.value ? [{
      interactionEventId: 'preview-answer', eventType: 'ANSWER', inputText: previewAnswer.value,
      replyText: currentPage.value?.answer,
    }] : []),
  ]
  return questionSkipped.value && unansweredOpening.value
    ? pageEvents.value.filter(event => event !== unansweredOpening.value) : pageEvents.value
})
const currentBranches = computed(() => approvedBranchesAt(props.book?.branches, currentPage.value?.pageNumber))
const navigationLocked = computed(() => edgeTurnBusy.value || turnBusy.value || interactionBusy.value || props.syncRequired)
const canTurnNext = computed(() => !navigationLocked.value && Boolean(readerPages.value[pageIndex.value + 1])
  && (reviewingHistory.value || props.session?.status === 'IN_PROGRESS'))
const canFinish = computed(() => !props.loading && !navigationLocked.value && props.session?.status === 'IN_PROGRESS' && (props.session?.preview || props.authenticated))
const mediaAllowed = computed(() => canFinish.value && !rereading.value)
const narrationKey = computed(() => props.authenticated && !props.loading && !props.syncRequired
  && !props.session?.preview && props.session?.status === 'IN_PROGRESS'
  && currentPage.value?.pageNumber === props.session.currentPage
  ? `${props.session.readingSessionId}:${currentPage.value.pageNumber}` : '')
const canSubmitFeedback = computed(() => mediaAllowed.value && Boolean(currentQuestion.value) && !quietAnswer.value && !questionSkipped.value && !questionBlocked.value)
const canSkipQuestion = computed(() => mediaAllowed.value && !questionSkipped.value)
const canReplaceQuestion = computed(() => mediaAllowed.value && Boolean(currentQuestion.value)
  && !questionSkipped.value && !questionBlocked.value && !guidanceLoading.value)
const canAnswer = computed(() => mediaAllowed.value && !questionSkipped.value && !questionBlocked.value)
const answerDisabled = computed(() => !canAnswer.value || voiceOpen.value)
const recordingBusy = computed(() => ['starting', 'recording', 'processing'].includes(voiceState.value))
const inlineAnswer = computed(() => childAnswerDraft.value?.text ?? '')
const canNarratePage = computed(() => mediaAllowed.value && !recordingBusy.value && !voiceOpen.value)
const narrationSelected = computed(() => isPageNarration.value && ['loading', 'playing'].includes(audioStatus.value))
const canPlayStoryAnswer = computed(() => storyAnswer.value && storyAnswer.value.revision === props.session.revision
  && storyAnswer.value.strategyType !== 'SAFETY_BLOCK' && !isYayaTimeout(storyAnswer.value))
const parentTip = computed(() => {
  if (props.session?.preview) return currentPage.value?.answer
  if (questionBlocked.value) return '先陪孩子聊聊画面中看得见的事物，再决定是否继续。'
  if (quietAnswer.value) return '给孩子一点时间，可以继续看这一页。'
  if (savedAnswer.value) return '孩子回答后，可以选“已理解”或“还没懂”继续聊。也可以请孩子指一指画面中支持他想法的细节。'
  if (currentQuestion.value) return `围绕第 ${currentPage.value.pageNumber} 页的小提问，给孩子一点观察和思考的时间。可以请孩子先指一指线索，再用自己的话说出来。`
  return '可以请孩子挑一个画面中最感兴趣的细节，说说自己看到了什么。'
})
const canSetChildMode = computed(() => props.authenticated && !props.session?.preview
  && props.session?.status === 'CREATED' && props.session.mode === 'PARENT_CHILD')
const hasReachedPathEnd = computed(() => {
  const pageNumber = props.session?.visitedPageNumbers?.at(-1)
  const page = pagesByNumber.value.get(pageNumber)
  return Boolean(page && pageNumber === props.session.currentPage && !page.defaultNextPageNumber
    && !approvedBranchesAt(props.book?.branches, pageNumber).length)
})
const atLastPage = computed(() => props.session?.status === 'IN_PROGRESS' && !rereading.value && hasReachedPathEnd.value)

watch([() => props.session?.readingSessionId, () => props.session?.status], ([id, status], [previousId, previousStatus]) => {
  if (id === previousId && status === 'FINISHED' && previousStatus === 'IN_PROGRESS' && hasReachedPathEnd.value) {
    recordPlanActivity(readingKey.value, Date.now(), 0, id)
  }
})
const reportActivities = computed(() => {
  if (props.report?.status !== 'READY' || !Array.isArray(props.report.activities)) return []
  return props.report.activities.filter(activity => activity?.name && Array.isArray(activity.materials) && Array.isArray(activity.steps))
})
const childBookChoices = computed(() => {
  const items = props.book ? [props.book, ...props.availableBooks] : props.availableBooks
  return [...new Map(items.filter((item) => item.storyVersionId).map((item) => [item.storyVersionId, item])).values()]
})

watch(transcriptEditor, (editor) => editor?.focus(), { flush: 'post' })
watch([() => props.loading, () => props.childSetup, canSetChildMode], ([loading, setup, available]) => {
  if (!loading && setup && available) openChildMode()
}, { immediate: true })

watch([() => props.session?.readingSessionId, () => props.session?.status, atLastPage, canFinish],
  ([id, status, isLast, ready], previous) => {
    if (id !== previous?.[0]) {
      endPromptSession = null
      completionOpen.value = false
    }
    if (status === 'FINISHED' && (id !== previous?.[0] || status !== previous?.[1])) {
      completionOpen.value = true
    } else if (isLast && ready && endPromptSession !== id) {
      endPromptSession = id
      completionOpen.value = true
    }
  }, { immediate: true },
)
watch(() => props.session?.status, status => {
  if (status === 'FINISHED') completionDialog.value?.focus()
}, { flush: 'post' })

watch([completionOpen, () => props.session?.status, () => props.report?.status], ([open, status, reportStatus], _, onCleanup) => {
  if (!open || status !== 'FINISHED' || reportStatus !== 'PENDING') return
  let timer
  let remaining = 45
  let cancelled = false
  async function poll() {
    await refreshProgress()
    if (!cancelled && --remaining > 0) timer = setTimeout(poll, 900)
  }
  timer = setTimeout(poll, 900)
  onCleanup(() => { cancelled = true; clearTimeout(timer) })
})

async function ensurePageQuestion(replaceQuestion = false) {
  if (!mediaAllowed.value || props.session?.preview || guidanceLoading.value || questionSkipped.value || questionBlocked.value) return
  if (replaceQuestion ? !canReplaceQuestion.value : currentQuestion.value || lastChildTurn.value || latestGuidanceEvent.value) return
  const key = pageGuidanceKey.value
  if (!replaceQuestion && autoGuidanceKey.value === key) return
  const previousGuidance = latestGuidanceEvent.value
  const previousTurnId = lastChildTurn.value?.interactionEventId
  autoGuidanceKey.value = key
  pendingGuidanceKey.value = key
  guidanceError.value = ''
  try {
    const saved = await props.requestGuidance('INITIAL')
    await nextTick()
    if (!saved && pageGuidanceKey.value === key && autoGuidanceKey.value === key && !turnBusy.value && !interactionBusy.value
        && !questionSkipped.value && !rereading.value && latestGuidanceEvent.value === previousGuidance
        && lastChildTurn.value?.interactionEventId === previousTurnId) {
      guidanceError.value = replaceQuestion ? '暂时没有新的问题，可以先继续读。' : '芽芽暂时没有想好问题。你也可以先说说你的想法。'
    } else if (saved && replaceQuestion && pageGuidanceKey.value === key
        && latestGuidanceEvent.value !== previousGuidance && latestGuidanceEvent.value?.strategyType === 'SKIP') {
      guidanceError.value = '暂时没有新的问题，可以先继续读。'
    }
    return saved
  } finally {
    if (pendingGuidanceKey.value === key) {
      pendingGuidanceKey.value = ''
    }
  }
}

watch(
  () => [
    props.session?.readingSessionId,
    props.session?.currentPage,
    props.session?.status,
    currentPage.value?.pageNumber,
    currentQuestion.value?.interactionEventId,
    questionSkipped.value,
    questionBlocked.value,
    mediaAllowed.value,
    props.syncRequired,
    lastChildTurn.value?.interactionEventId,
  ],
  () => { void ensurePageQuestion() },
  { immediate: true },
)

function showIndex(index) {
  pageIndex.value = Math.max(0, index)
  flipBook.value?.showPage(pageIndex.value)
}

watch(
  [() => props.session?.readingSessionId, () => props.session?.currentPage, progressIndex],
  () => showIndex(progressIndex.value),
  { immediate: true },
)

async function onPageChange({ storyIndex }) {
  const target = readerPages.value[storyIndex]
  if (!target || turnBusy.value || interactionBusy.value || props.syncRequired) {
    flipBook.value?.showPage(pageIndex.value)
    return
  }
  if (storyIndex === pageIndex.value) return
  stopNarration()
  closeStoryQuestion()
  if (storyIndex <= progressIndex.value) {
    childAnswerDraft.value = null
    showIndex(storyIndex)
    return
  }
  if (rereading.value || props.session.status !== 'IN_PROGRESS') {
    flipBook.value?.showPage(pageIndex.value)
    return
  }
  // The completed fold stays visible while the server confirms the page.
  turnBusy.value = true
  try {
    await props.recordPage(target.pageNumber)
  } catch (error) {
    audioMessage.value = describeApiError(error)
  } finally {
    showIndex(progressIndex.value)
    turnBusy.value = false
  }
}

async function turnPage(index) {
  if (navigationLocked.value) return
  const animation = flipBook.value?.flipToPage?.(index)
  if (!animation) return onPageChange({ storyIndex: index })
  edgeTurnBusy.value = true
  stopNarration()
  closeStoryQuestion()
  try {
    await animation
  } catch {
    flipBook.value?.showPage(pageIndex.value)
    audioMessage.value = '翻页暂时失败，请重试'
  } finally {
    edgeTurnBusy.value = false
  }
}

async function finishReading() {
  if (!canFinish.value) return
  stopNarration()
  closeVoice()
  turnBusy.value = true
  try {
    if (!await props.completeReading()) audioMessage.value = '暂未确认阅读完成，请核对进度后重试。'
  } catch (error) { audioMessage.value = describeApiError(error) }
  finally { turnBusy.value = false }
}

function stopNarration() {
  avatarMedia.value = null
  previewSpeaking.value = false
  isPageNarration.value = false
  audioSource = ''
  automaticReply = false
  audioGeneration += 1
  speechRequest?.abort()
  speechRequest = null
  if (audio) {
    audio.onended = audio.onerror = null
    audio.pause()
    if (audio === preparedPageAudio?.node) audio.currentTime = 0
    else releaseAudio(audio)
    audio = null
  }
  window.speechSynthesis?.cancel()
  audioStatus.value = 'idle'
  audioMessage.value = ''
  replyAudioMessage.value = ''
}

function toggleReplyAutoplay() {
  autoplayReplies.value = !autoplayReplies.value
  try { localStorage.setItem(autoplayKey, autoplayReplies.value ? 'on' : 'off') } catch { /* The toggle still works for this view. */ }
  if (!autoplayReplies.value && automaticReply) stopNarration()
}

function voiceSnapshot() {
  return { readingSessionId: props.session.readingSessionId, pageNumber: currentPage.value.pageNumber, revision: props.session.revision }
}

function releaseAudio(node) {
  node.removeAttribute('src')
  node.load()
}

function clearPreparedAudio() {
  const previous = preparedPageAudio
  preparedPageAudio = null
  previous?.controller.abort()
  if (previous?.node && previous.node !== audio) releaseAudio(previous.node)
}

function preparePageAudio(key) {
  if (preparedPageAudio?.key === key && !(Date.now() >= preparedPageAudio.expiresAt)) {
    return preparedPageAudio.promise
  }
  clearPreparedAudio()
  const entry = { key, controller: new AbortController() }
  preparedPageAudio = entry
  entry.promise = synthesize({ ...voiceSnapshot(), preload: true }, entry.controller.signal).then(data => {
    if (preparedPageAudio !== entry) return null
    entry.expiresAt = Date.parse(data.expiresAt)
    entry.node = new Audio()
    entry.node.preload = 'auto'
    entry.node.src = data.audioUrl
    return entry.node
  }).catch(error => {
    if (preparedPageAudio === entry) clearPreparedAudio()
    throw error
  })
  return entry.promise
}

watch(narrationKey, (key) => {
  clearPreparedAudio()
  if (key && pageNarrationSession === props.session.readingSessionId) void preparePageAudio(key).catch(() => {})
}, { immediate: true, flush: 'post' })

async function playNarration(interactionEventId = null, readReply = false, autoplay = false) {
  if (!canNarratePage.value) return
  const source = readReply ? 'reply-' + (interactionEventId ?? 'preview') : interactionEventId ?? 'page'
  if (['playing', 'loading'].includes(audioStatus.value)) {
    const switchSource = source !== audioSource
    stopNarration()
    if (!switchSource) return
  }
  if (!currentPage.value || !mediaAllowed.value) return
  stopNarration()
  audioSource = source
  automaticReply = autoplay
  isPageNarration.value = source === 'page'
  const conversationAudio = Boolean(interactionEventId || readReply)
  const message = conversationAudio ? replyAudioMessage : audioMessage
  const generation = audioGeneration
  const pageNumber = currentPage.value.pageNumber
  if (!props.session.preview) {
    try {
      audioStatus.value = 'loading'
      message.value = conversationAudio ? '正在准备芽芽的语音…' : '正在生成朗读'
      let node
      if (interactionEventId) {
        speechRequest = new AbortController()
        const data = await synthesize(readReply ? { interactionEventId, readReply } : { interactionEventId }, speechRequest.signal)
        if (generation !== audioGeneration) return
        node = new Audio(data.audioUrl)
      } else {
        pageNarrationSession = props.session.readingSessionId
        node = await preparePageAudio(narrationKey.value)
      }
      if (!node || generation !== audioGeneration) return
      audio = node
      audio.onended = () => { stopNarration(); if (!conversationAudio) message.value = '朗读完成' }
      audio.onerror = () => {
        if (!conversationAudio) clearPreparedAudio()
        stopNarration()
        message.value = conversationAudio ? '语音暂时无法播放，可以手动重试。' : '播放失败，文字仍可阅读'
      }
      await audio.play()
      if (generation !== audioGeneration) return
      avatarMedia.value = node
      audioStatus.value = 'playing'
      message.value = conversationAudio ? '芽芽正在说…' : `正在朗读第 ${pageNumber} 页`
    } catch (error) {
      if (generation !== audioGeneration) return
      if (audio === preparedPageAudio?.node) clearPreparedAudio()
      stopNarration()
      audioStatus.value = 'error'
      message.value = autoplay ? '语音未能自动播放，可以点下方按钮重试。' : describeApiError(error)
    }
    return
  }
  if ('speechSynthesis' in window) {
    speechSynthesis.cancel()
    const utterance = new SpeechSynthesisUtterance(readReply ? currentPage.value.answer : currentPage.value.text)
    utterance.onstart = () => { if (generation === audioGeneration) previewSpeaking.value = true }
    utterance.lang = 'zh-CN'
    utterance.rate = .92
    utterance.onend = () => { if (generation === audioGeneration) { previewSpeaking.value = false; audioStatus.value = 'idle'; message.value = '朗读完成' } }
    utterance.onerror = () => { if (generation === audioGeneration) { previewSpeaking.value = false; audioStatus.value = 'error'; message.value = '浏览器朗读失败，文字仍可阅读' } }
    audioStatus.value = 'playing'
    message.value = '正在使用浏览器朗读'
    speechSynthesis.speak(utterance)
  } else {
    audioStatus.value = 'error'
    message.value = '当前浏览器不支持语音播放'
  }
}

async function toggleRecording() {
  voiceError.value = ''
  if (preparedPageAudio && !preparedPageAudio.node) clearPreparedAudio()
  if (['starting', 'processing'].includes(voiceState.value)) return
  if (voiceState.value === 'recording') {
    submitRecording = true
    voiceState.value = 'processing'
    recorder?.stop()
    return
  }
  if (!(voiceOpen.value ? mediaAllowed.value : canAnswer.value)) return
  if (props.session?.preview || !props.authenticated) {
    voiceState.value = 'unavailable'
    voiceError.value = '当前是本地预览模式。登录并创建后端阅读会话后才能上传录音。'
    editQuestionText()
    return
  }
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    voiceState.value = 'unavailable'
    voiceError.value = '当前浏览器不支持录音，可以输入文字。'
    editQuestionText()
    return
  }
  const generation = ++voiceGeneration
  submitRecording = false
  const snapshot = voiceSnapshot()
  let stream = null
  try {
    voiceState.value = 'starting'
    stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    if (generation !== voiceGeneration) {
      stream.getTracks().forEach((track) => track.stop())
      return
    }
    recordingStream = stream
    const chunks = []
    const activeRecorder = new MediaRecorder(stream)
    recorder = activeRecorder
    activeRecorder.ondataavailable = (event) => {
      if (event.data.size) chunks.push(event.data)
    }
    activeRecorder.onstop = async () => {
      stream.getTracks().forEach((track) => track.stop())
      if (generation !== voiceGeneration) return
      recorder = recordingStream = null
      if (!submitRecording) { voiceState.value = 'idle'; return }
      if (!chunks.some((chunk) => chunk.size)) {
        voiceState.value = 'error'
        voiceError.value = '没有录到声音，请重新录制。'
        return
      }
      const mimeType = chunks.find((chunk) => chunk.type)?.type || activeRecorder.mimeType || 'audio/webm'
      const blob = new Blob(chunks, { type: mimeType })
      voiceState.value = 'processing'
      try {
        recognitionRequest = new AbortController()
        const result = await transcribe(blob, snapshot, recognitionRequest.signal)
        if (generation !== voiceGeneration) return
        transcript.value = { text: result.text, status: result.reliable === true ? 'recognized' : 'draft', source: 'recording' }
        voiceState.value = 'idle'
      } catch (error) {
        if (generation !== voiceGeneration) return
        voiceState.value = 'error'
        voiceError.value = describeApiError(error)
      }
    }
    activeRecorder.onerror = () => {
      if (generation !== voiceGeneration) return
      cancelRecording()
      voiceState.value = 'error'
      voiceError.value = '录音失败，请重新录制。'
    }
    activeRecorder.start()
    if (voiceOpen.value) storyQuestionDraft.value = null
    voiceState.value = 'recording'
  } catch {
    stream?.getTracks().forEach((track) => track.stop())
    if (generation !== voiceGeneration) return
    cancelRecording()
    voiceState.value = 'error'
    voiceError.value = '麦克风不可用，可以输入文字。'
    editQuestionText()
  }
}

function editQuestionText() {
  if (transcript.value?.status === 'draft') return
  transcript.value = { text: transcript.value?.text || '', status: 'draft', source: 'typed' }
}

function confirmTranscript() {
  const draft = transcript.value
  if (draft?.status !== 'draft' || !draft.text.trim()) return
  draft.text = draft.text.trim()
  draft.status = 'confirmed'
  voiceError.value = ''
}

function setInlineAnswer(event) {
  if (answerDisabled.value || recordingBusy.value) return
  transcript.value = { text: event.target.value, status: 'draft', source: transcript.value?.source ?? 'typed' }
}

function recordInlineAnswer() {
  if (answerDisabled.value) return
  if (voiceState.value !== 'recording') stopNarration()
  void toggleRecording()
}

function cancelOrClearInlineRecording() {
  if (!recordingBusy.value) childAnswerDraft.value = null
  cancelRecording()
  voiceError.value = ''
}

function submitInlineAnswer() {
  if (answerDisabled.value || recordingBusy.value || !inlineAnswer.value.trim()) return
  confirmTranscript()
  return submitConfirmedAnswer()
}

function openStoryQuestion() {
  if (!mediaAllowed.value || recordingBusy.value) return
  stopNarration()
  cancelRecording()
  voiceOpen.value = true
  voiceState.value = 'idle'
  storyQuestionDraft.value = null
  voiceError.value = ''
  editQuestionText()
}

async function submitUnderstanding(feedback) {
  if (!canSubmitFeedback.value || interactionBusy.value) return
  interactionBusy.value = true
  guidanceError.value = ''
  try {
    const saved = await props.requestGuidance(feedback)
    if (!saved) guidanceError.value = '理解程度尚未保存，请先确认当前进度后重试。'
  } finally {
    interactionBusy.value = false
  }
}

async function skipQuestion() {
  if (!canSkipQuestion.value || interactionBusy.value) return
  interactionBusy.value = true
  guidanceError.value = ''
  try {
    const saved = await props.requestGuidance('SKIPPED')
    if (!saved) guidanceError.value = '本页问题尚未跳过，请先确认当前进度后重试。'
  } finally {
    interactionBusy.value = false
  }
}

async function chooseStoryBranch(branch) {
  if (!mediaAllowed.value || interactionBusy.value || !branch?.branchId) return
  interactionBusy.value = true
  guidanceError.value = ''
  try {
    const saved = await props.chooseBranch(branch.branchId)
    if (!saved) guidanceError.value = '故事分支尚未确认，请检查提示后重试。'
  } finally {
    interactionBusy.value = false
  }
}

async function submitConfirmedAnswer() {
  const text = transcript.value?.text?.trim()
  if (!text || interactionBusy.value || transcript.value?.status === 'draft') return
  if (props.session?.preview) {
    previewAnswer.value = text
    closeVoice()
    return
  }
  await submitReadingTurn(text, voiceOpen.value || (showParentFollowup.value && /[？?]$/.test(text)))
}

async function retryReadingTurn() {
  const turn = retryableAnswer.value
  if (!turn || !mediaAllowed.value || recordingBusy.value || voiceOpen.value) return
  await submitReadingTurn(turn.text, turn.question)
}

async function submitReadingTurn(text, isStoryQuestion) {
  if (interactionBusy.value || props.syncRequired) return
  if (automaticReply) stopNarration()
  replyAudioMessage.value = ''
  interactionBusy.value = true
  voiceError.value = ''
  const submission = { view: answerViewKey.value, isStoryQuestion }
  const fromDialog = voiceOpen.value
  const previousEventId = props.events.at(-1)?.interactionEventId ?? 0
  pendingAnswerView.value = submission
  replyProgress.start()
  let saved = false
  try {
    saved = isStoryQuestion ? await props.askQuestion(text) : await props.submitAnswer(text)
    await nextTick()
    if (pendingAnswerView.value !== submission || answerViewKey.value !== submission.view) return
    if (saved) {
      if (fromDialog) closeStoryQuestion()
      else childAnswerDraft.value = null
    } else if (!props.syncRequired) {
      voiceError.value = isStoryQuestion ? '提问尚未确认保存，请核对进度后重试。' : '回答尚未确认保存，请检查页面提示后重试。'
    }
  } finally {
    if (pendingAnswerView.value === submission) clearPendingAnswer()
  }
  if (!saved || !autoplayReplies.value || answerViewKey.value !== submission.view || !canNarratePage.value
      || ['playing', 'loading'].includes(audioStatus.value)) return
  const reply = isStoryQuestion ? storyAnswer.value : savedAnswer.value
  if (reply?.interactionEventId !== props.events.at(-1)?.interactionEventId
      || !(reply?.interactionEventId > previousEventId)) return
  if (isStoryQuestion
    ? canPlayStoryAnswer.value && reply.status === 'GENERATED' && reply.agentReceipt?.decision !== 'FALLBACK'
    : canPlayYayaReply(reply, props.session.revision, reply.interactionEventId) && reply.agentReceipt.decision !== 'FALLBACK') {
    void playNarration(reply.interactionEventId, !isStoryQuestion, true)
  }
}

function clearPendingAnswer() {
  if (!pendingAnswerView.value) return
  pendingAnswerView.value = null
  interactionBusy.value = false
  replyProgress.stop()
}

function cancelRecording() {
  voiceGeneration += 1
  submitRecording = false
  recognitionRequest?.abort()
  recognitionRequest = null
  if (recorder) {
    recorder.onstop = recorder.ondataavailable = recorder.onerror = null
    if (recorder.state !== 'inactive') recorder.stop()
    recorder = null
  }
  recordingStream?.getTracks().forEach((track) => track.stop())
  recordingStream = null
  voiceState.value = 'idle'
}

function closeStoryQuestion() {
  cancelRecording()
  storyQuestionDraft.value = null
  voiceOpen.value = false
  voiceError.value = ''
}

function closeVoice() {
  closeStoryQuestion()
  childAnswerDraft.value = null
}

function leaveReader() {
  stopNarration()
  closeVoice()
  emit('back', props.book)
}

function openChildMode() {
  if (!canSetChildMode.value || navigationLocked.value) return
  childMinutes.value = 10
  childAllowedVersions.value = props.book?.storyVersionId ? [props.book.storyVersionId] : []
  childModeOpen.value = true
}

function toggleChildBook(versionId) {
  if (versionId === props.book?.storyVersionId) return
  childAllowedVersions.value = childAllowedVersions.value.includes(versionId)
    ? childAllowedVersions.value.filter((id) => id !== versionId)
    : [...childAllowedVersions.value, versionId]
}

async function submitChildMode() {
  if (childModeBusy.value || !childAllowedVersions.value.length) return
  childModeBusy.value = true
  try {
    const entered = await props.enterChildModeAction(
      props.session.readingSessionId,
      childAllowedVersions.value,
      childMinutes.value * 60,
    )
    if (entered) childModeOpen.value = false
  } finally {
    childModeBusy.value = false
  }
}

async function refreshProgress() {
  if (turnBusy.value) return
  const syncingProgress = props.syncRequired
  turnBusy.value = true
  try { await props.refreshReading() } catch (error) { audioMessage.value = describeApiError(error) }
  finally {
    if (syncingProgress) showIndex(progressIndex.value)
    turnBusy.value = false
  }
}

// A recording uses a revision-bound recognition request. Narration belongs to the page.
// An ASK write changes the revision without changing the child's question.
watch(() => props.session?.revision, closeStoryQuestion)
watch([answerViewKey, () => props.loading, () => props.authenticated, () => props.accountId], () => {
  clearPendingAnswer()
  voiceError.value = ''
})
watch([() => currentQuestion.value?.interactionEventId, questionSkipped, questionBlocked], () => {
  if (!voiceOpen.value) cancelRecording()
  if (questionSkipped.value || questionBlocked.value) childAnswerDraft.value = null
})
watch([
  () => props.session?.readingSessionId,
  () => props.session?.currentPage,
  () => props.session?.status,
  () => props.authenticated,
  () => props.loading,
  () => props.syncRequired,
], ([id, pageNumber], [previousId, previousPage]) => {
  if (id !== previousId || pageNumber !== previousPage) {
    previewAnswer.value = ''
    guidanceError.value = ''
  }
  stopNarration()
  closeVoice()
})
onBeforeUnmount(() => { clearPendingAnswer(); clearPreparedAudio(); stopNarration(); closeVoice() })
</script>

<template>
  <main v-if="loading" class="reader-page page-width">
    <div class="reader-loading"><div><div class="spinner" style="margin:0 auto 12px" /><p>正在恢复阅读会话…</p></div></div>
  </main>
  <main v-else-if="book && session" class="reader-page page-width reader-page--storybook">
    <div class="reader-heading">
      <div>
        <button class="text-button" type="button" @click="leaveReader">← 返回绘本详情</button>
        <h1>{{ book.title }}</h1>
        <p v-if="session.preview || syncRequired || turnBusy || rereading" role="status">
          {{ session.preview ? '本地预览' : syncRequired ? '进度待确认' : turnBusy ? '正在同步进度' : `回看已读页，服务端进度为第 ${session.currentPage} 页` }}
        </p>
        <p v-if="rereading && session.status === 'IN_PROGRESS'">回看期间仅阅读文字和插图；返回当前进度后可继续朗读与录音。</p>
        <button v-if="syncRequired" class="secondary" type="button" :disabled="turnBusy" @click="refreshProgress">确认并同步进度</button>
        <button v-else-if="session.status === 'CREATED' && !childSetup" class="secondary" type="button" :disabled="syncRequired" @click="emit('retry-start')">重试同步阅读</button>
        <button v-if="session.status === 'IN_PROGRESS'" class="secondary" type="button" :disabled="!canFinish" @click="finishReading">结束本次阅读</button>
        <button v-else-if="session.status === 'FINISHED'" class="secondary" type="button" @click="completionOpen = true">查看小结</button>
        <button v-if="canSetChildMode" class="secondary" type="button" :disabled="navigationLocked" @click="openChildMode">设置并进入儿童模式</button>
        <button
          v-if="authenticated && !session.preview && canContinueStory(session, book)"
          class="secondary"
          type="button"
          @click="emit('continue-story')"
        >续写这个故事</button>
      </div>
      <span v-if="session.status === 'FINISHED' || session.mode === 'CHILD_SOLO'" class="pill">{{ session.status === 'FINISHED' ? '本次阅读已完成' : '儿童自主阅读' }}</span>
    </div>

    <div class="reader-layout">
      <section class="reader-main">
        <div class="flipbook-stage">
          <div class="reader-book-area" tabindex="0" aria-label="绘本，可用左右方向键翻页"
               @keydown.left.self.prevent="pageIndex > 0 && !navigationLocked && turnPage(pageIndex - 1)"
               @keydown.right.self.prevent="canTurnNext && turnPage(pageIndex + 1)">
            <FlipBook
              ref="flipBook"
              :key="`${session.readingSessionId}-${reviewingHistory}`"
              :pages="readerPages"
              :book-pages="book.pages"
              :page-count="book.pageCount"
              :visit-pages="reviewingHistory || rereading ? visitedPages : null"
              :title="book.title"
              :start-page="pageIndex"
              :disabled="navigationLocked"
              :can-narrate="canNarratePage"
              @page-change="onPageChange"
              @narrate="playNarration()"
              @error="audioMessage = $event"
            />
            <button class="reader-edge reader-edge--previous" type="button" :disabled="pageIndex === 0 || navigationLocked" @click="turnPage(pageIndex - 1)">
              <span aria-hidden="true">‹</span><span class="sr-only">上一页</span>
            </button>
            <button class="reader-edge reader-edge--next" type="button" :disabled="!canTurnNext" @click="turnPage(pageIndex + 1)">
              <span aria-hidden="true">›</span><span class="sr-only">下一页</span>
            </button>
          </div>
        </div>
        <button v-if="atLastPage && !completionOpen" class="primary reader-finish-action" type="button" :disabled="!canFinish" @click="completionOpen = true">完成本次共读</button>
      </section>

      <aside class="reader-side">
        <section class="side-card narration-card">
          <h2><span class="reader-card-icon reader-card-icon--book" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M12 5c-3-2-6-2-10-1v15c4-1 7-1 10 1 3-2 6-2 10-1V4c-4-1-7-1-10 1Zm0 0v15"/></svg></span> 阅读模式</h2>
          <div class="reader-mode-options" role="group" aria-label="阅读模式">
            <button type="button" :aria-pressed="!narrationSelected" @click="stopNarration">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M12 5c-3-2-6-2-10-1v15c4-1 7-1 10 1 3-2 6-2 10-1V4c-4-1-7-1-10 1Zm0 0v15"/></svg>
              <span>亲子共读<small>（自由阅读）</small></span>
              <span v-if="!narrationSelected" class="mode-check" aria-hidden="true">✓</span>
            </button>
            <button class="reader-narration-button" type="button" :aria-pressed="narrationSelected" :disabled="!canNarratePage" @click="playNarration()">
              <span class="mode-play-icon" aria-hidden="true">{{ narrationSelected ? 'Ⅱ' : '▶' }}</span>
              <span>{{ audioStatus === 'playing' && narrationSelected ? '暂停朗读' : audioStatus === 'loading' && narrationSelected ? '取消朗读' : '朗读' }}<small>（听绘本朗读）</small></span>
              <span v-if="narrationSelected" class="mode-check" aria-hidden="true">✓</span>
            </button>
          </div>
          <p v-if="audioMessage" class="narration-status" role="status">{{ audioMessage }}</p>
        </section>
        <section class="side-card question-card">
          <div class="reader-chat-heading">
            <h2><span class="reader-card-icon reader-card-icon--question" aria-hidden="true">…</span> 和芽芽聊聊</h2>
            <button v-if="showParentFollowup && session.status === 'IN_PROGRESS'" class="reader-autoplay" type="button"
              role="switch" aria-label="芽芽回复自动播音" :aria-checked="autoplayReplies" @click="toggleReplyAutoplay">
              <span>回复自动播音</span><span class="reader-autoplay-track" aria-hidden="true"></span>
            </button>
          </div>
          <p class="reader-chat-intro">看到什么、想到什么，都可以和芽芽说。</p>
          <div class="reader-chat-body">
            <div v-if="session.status !== 'FINISHED'" class="reader-mascot">
              <YayaAvatar :media="avatarMedia" :speaking="previewSpeaking" :listening="voiceState === 'recording'" :thinking="!!pendingAnswerView || guidanceLoading" />
            </div>
            <ReaderConversation :events="conversationEvents" :visit-key="answerViewKey" :opening-id="highlightedOpening" />
          </div>
          <p v-if="questionSkipped" class="question-saved" role="status">这一页的提问已跳过，可以继续翻页。</p>
          <p v-else-if="questionBlocked && !latestGuidanceEvent.outputText" class="question-saved" role="status">这个问题先请家长和孩子一起聊一聊。</p>
          <p v-else-if="guidanceLoading && !currentQuestion" class="question-saved" role="status">芽芽正在想……</p>
          <p v-if="guidanceError" class="question-error" role="alert">{{ guidanceError }}</p>
          <p v-if="pendingAnswerView && !voiceOpen" class="question-reply" role="status">{{ replyProgressMessage }}</p>
          <p v-else-if="answerStatus" class="question-saved" role="status">{{ answerStatus }}</p>
          <p v-if="replyAudioMessage" class="question-saved" role="status">{{ replyAudioMessage }}</p>
          <button v-if="retryableAnswer && !retryableAnswer.question" class="text-button question-retry" type="button" :disabled="!mediaAllowed || recordingBusy || voiceOpen" @click="retryReadingTurn">再试一次</button>
          <button v-if="(session.preview && previewAnswer) || (authenticated && canPlayYayaReply(savedAnswer, session.revision, events.at(-1)?.interactionEventId))" class="text-button" type="button" :disabled="!canNarratePage || answerPending" @click="playNarration(savedAnswer?.interactionEventId, true)">播放芽芽的回应</button>
          <form class="reader-answer" @submit.prevent="submitInlineAnswer">
            <div class="reader-answer-input">
              <button class="mic-button" type="button" :class="{ recording: voiceState === 'recording' }" :disabled="answerDisabled || guidanceLoading || voiceState === 'starting' || voiceState === 'processing'" :aria-label="voiceState === 'recording' ? '停止并识别' : '开始录音'" @click="recordInlineAnswer">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
                  <rect v-if="voiceState === 'recording'" x="6" y="6" width="12" height="12" rx="2" fill="currentColor" stroke="none"/>
                  <template v-else>
                    <rect x="9" y="2" width="6" height="13" rx="3" fill="currentColor" stroke="none"/>
                    <path d="M5 10v2a7 7 0 0 0 14 0v-2M12 19v3m-3 0h6"/>
                  </template>
                </svg>
              </button>
              <textarea aria-label="输入孩子的回答" :value="inlineAnswer" placeholder="说说你的想法，或者问问芽芽……" maxlength="200" rows="1" :disabled="!canAnswer || voiceOpen || recordingBusy" @input="setInlineAnswer"></textarea>
              <button class="primary reader-submit-answer" type="submit" :disabled="answerDisabled || recordingBusy || !inlineAnswer.trim()">
                <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M22 2 2.5 9.2a.8.8 0 0 0 .05 1.52L9 13l2.25 6.5a.8.8 0 0 0 1.52.05L22 2ZM10 12.2l7.4-5.6-5.6 7.4-.69 2.1L10 12.2Z"/></svg>
                {{ interactionBusy ? '正在保存…' : '告诉芽芽' }}
              </button>
            </div>
            <div v-if="!voiceOpen && (recordingBusy || childAnswerDraft?.source === 'recording')" class="reader-answer-state">
              <span role="status">{{ voiceState === 'recording' ? '正在录音，点停止后识别' : voiceState === 'starting' ? '正在申请麦克风' : voiceState === 'processing' ? '正在识别' : '请核对转写，修改后再提交' }}</span>
              <button class="text-button" type="button" @click="cancelOrClearInlineRecording">{{ recordingBusy ? '取消录音' : '清除转写' }}</button>
            </div>
            <p v-if="!voiceOpen && voiceError" class="question-error" role="alert">{{ voiceError }}</p>
          </form>
          <div class="question-secondary">
            <button class="text-button" type="button" :disabled="!canSkipQuestion || recordingBusy" @click="skipQuestion">先继续看</button>
            <button v-if="!session.preview" class="text-button" type="button" :disabled="!mediaAllowed || guidanceLoading || recordingBusy" @click="openStoryQuestion">问问芽芽</button>
            <button v-if="!session.preview" class="text-button" type="button" :disabled="!canReplaceQuestion || recordingBusy" @click="ensurePageQuestion(true)">再问一个</button>
          </div>
          <details v-if="canSubmitFeedback" class="reader-feedback">
            <summary>阅读反馈</summary>
            <div>
              <button class="text-button" type="button" :disabled="guidanceLoading || recordingBusy" @click="submitUnderstanding('UNDERSTOOD')">已理解</button>
              <button class="text-button" type="button" :disabled="guidanceLoading || recordingBusy" @click="submitUnderstanding('NOT_UNDERSTOOD')">还没懂</button>
            </div>
          </details>
          <div v-if="storyAnswer" class="question-saved" role="status">
            <p v-if="describeYayaReceipt(storyAnswer.agentReceipt)" role="status">{{ describeYayaReceipt(storyAnswer.agentReceipt) }}</p>
            <button v-if="mediaAllowed && canPlayStoryAnswer" class="text-button" type="button" :disabled="!canNarratePage" @click="playNarration(storyAnswer.interactionEventId)">播放故事回答</button>
          </div>
          <button v-if="retryableAnswer?.question" class="text-button question-retry" type="button" :disabled="!mediaAllowed || recordingBusy || voiceOpen" @click="retryReadingTurn">再试一次</button>
        </section>
        <details v-if="session.mode !== 'CHILD_SOLO'" class="side-card parent-tip">
          <summary><span class="reader-card-icon reader-card-icon--tip" aria-hidden="true">›</span>给家长的共读提示</summary>
          <p>{{ parentTip }}</p>
        </details>
        <section v-if="currentBranches.length" class="side-card branch-card">
          <h2>选一选，故事往哪儿走</h2>
          <p>选择后会保存为本次阅读路线。</p>
          <div class="branch-actions">
            <button
              v-for="branch in currentBranches"
              :key="branch.branchId"
              class="secondary"
              type="button"
              :disabled="!mediaAllowed || interactionBusy || guidanceLoading"
              @click="chooseStoryBranch(branch)"
            >
              {{ branch.choiceLabel }}
            </button>
          </div>
        </section>
      </aside>
    </div>

    <div v-if="completionOpen" class="modal-backdrop">
      <section ref="completionDialog" v-modal-focus="() => { if (!turnBusy) completionOpen = false }" class="modal-card reader-completion reader-summary" role="dialog" aria-modal="true" aria-labelledby="reader-summary-title">
        <div class="modal-head">
          <div>
            <span v-if="session.status === 'FINISHED'" class="pill">✓ 阅读完成</span>
            <h2 id="reader-summary-title">{{ session.status === 'FINISHED' ? '本次共读小结' : atLastPage ? '读到最后一页啦！' : '结束本次阅读？' }}</h2>
            <p>{{ book.title }}</p>
          </div>
          <button class="modal-close" type="button" aria-label="关闭阅读完成窗口" :disabled="turnBusy" @click="completionOpen = false">×</button>
        </div>
        <template v-if="session.status === 'FINISHED'">
          <p v-if="!report" role="status">小结暂未加载，可以刷新查看。</p>
          <p v-else-if="report.status === 'PENDING'" role="status">小结正在生成，以下是已保存的阅读记录。</p>
          <p v-else-if="report.status === 'FAILED'" role="status">小结生成失败，已保留本次阅读记录。</p>
          <p v-else-if="report.status === 'READY'" role="status">小结已生成。</p>
          <p v-if="report?.summary" class="address">{{ report.summary }}</p>
          <section v-for="(activity, index) in reportActivities" :key="index" class="report-activity">
            <h3>亲子活动 · {{ activity.name }}</h3>
            <p>准备材料：{{ activity.materials.join('、') }}</p>
            <h4>活动步骤</h4>
            <ol>
              <li v-for="(step, position) in activity.steps" :key="position">{{ step }}</li>
            </ol>
          </section>
          <button v-if="!report || report.status === 'PENDING'" class="secondary" type="button" :disabled="turnBusy" @click="refreshProgress">刷新小结</button>
          <button class="primary" type="button" @click="emit('library')">返回绘本馆</button>
        </template>
        <template v-else>
          <p>读完后可以保存本次阅读记录，并生成共读小结。</p>
          <p v-if="audioMessage" role="status">{{ audioMessage }}</p>
          <div class="question-actions">
            <button v-if="syncRequired" class="secondary" type="button" :disabled="turnBusy" @click="refreshProgress">核对阅读进度</button>
            <button v-else class="primary" type="button" :disabled="!canFinish" @click="finishReading">{{ turnBusy ? '正在保存…' : '完成阅读并生成小结' }}</button>
            <button class="secondary" type="button" :disabled="turnBusy" @click="completionOpen = false">继续阅读</button>
          </div>
        </template>
      </section>
    </div>

    <div v-if="voiceOpen" class="modal-backdrop" @click.self="closeStoryQuestion">
      <section v-modal-focus="closeStoryQuestion" class="modal-card voice-card" role="dialog" aria-modal="true" aria-labelledby="voice-title">
        <div class="modal-head">
          <div><h2 id="voice-title">问问芽芽</h2><p>{{ book.title }} · 第 {{ currentPage?.pageNumber }} 页</p></div>
          <button class="modal-close" type="button" aria-label="关闭本页问题" @click="closeStoryQuestion">×</button>
        </div>
        <p v-if="voiceError" class="form-error" role="alert">{{ voiceError }}</p>
        <p v-if="pendingAnswerView?.isStoryQuestion" role="status">{{ replyProgressMessage }}</p>
        <template v-if="transcript && voiceState !== 'starting'">
          <div class="transcript-box">
            <template v-if="transcript.status === 'draft'">
              <label for="voice-transcript">{{ transcript.source === 'typed' ? '输入问题' : '待确认的转写' }}</label>
              <p id="transcript-hint">{{ transcript.source === 'typed' ? '输入文字，或录一段语音。' : '请核对孩子说的话，确认前可以修改文字。' }}</p>
              <textarea id="voice-transcript" ref="transcriptEditor" v-model="transcript.text" aria-describedby="transcript-hint" maxlength="200" rows="3"></textarea>
            </template>
            <template v-else>
              <h3 role="status">{{ transcript.source === 'typed' ? '已确认的文字' : transcript.status === 'confirmed' ? '已确认的转写' : '识别到的回答' }}</h3>
              <p>{{ transcript.text }}</p>
            </template>
          </div>
          <p>确认问题后提交，芽芽会根据本页内容回答。</p>
          <div class="modal-actions">
            <button class="secondary" type="button" :disabled="interactionBusy" @click="toggleRecording">{{ transcript.source === 'typed' ? '开始录音' : '重新录音' }}</button>
            <button v-if="transcript.status === 'draft'" class="primary" type="button" :disabled="!transcript.text.trim()" @click="confirmTranscript">{{ transcript.source === 'typed' ? '确认文字' : '确认转写' }}</button>
            <template v-else>
              <button class="secondary" type="button" :disabled="interactionBusy" @click="closeStoryQuestion">关闭</button>
              <button class="primary" type="button" :disabled="interactionBusy" @click="submitConfirmedAnswer">{{ interactionBusy ? '正在保存…' : '提交问题' }}</button>
            </template>
          </div>
        </template>
        <template v-else>
          <div class="voice-center">
            <button class="mic-button" :class="{ recording: voiceState === 'recording' }" :disabled="['starting', 'processing'].includes(voiceState)" :aria-label="voiceState === 'recording' ? '停止并识别' : '开始录音'" type="button" @click="toggleRecording">
              {{ voiceState === 'recording' ? '■' : '◉' }}
            </button>
            <h3>{{ voiceState === 'recording' ? '正在录音，点停止后识别' : voiceState === 'starting' ? '正在申请麦克风' : voiceState === 'processing' ? '正在识别' : '点一下，说出你的回答' }}</h3>
            <p v-if="!voiceError">点击“停止并识别”会上传本段录音，识别结果将在这里显示。取消会丢弃录音。</p>
          </div>
          <button v-if="['idle', 'error', 'unavailable'].includes(voiceState)" class="secondary" type="button" @click="editQuestionText">直接输入文字</button>
          <button class="secondary" type="button" @click="closeStoryQuestion">取消并关闭</button>
        </template>
      </section>
    </div>

    <div v-if="childModeOpen" class="modal-backdrop" @click.self="childModeOpen = false">
      <section v-modal-focus="() => { if (!childModeBusy) childModeOpen = false }" class="modal-card" role="dialog" aria-modal="true" aria-labelledby="child-mode-title">
        <div class="modal-head">
          <div><h2 id="child-mode-title">交接给儿童自主阅读</h2><p>开启后当前浏览器会切换为受限儿童会话，家长导航和档案将不可访问。</p></div>
          <button class="modal-close" type="button" aria-label="关闭儿童模式设置" :disabled="childModeBusy" @click="childModeOpen = false">×</button>
        </div>
        <div class="form-field">
          <span>本次阅读时长</span>
          <select v-model.number="childMinutes" :disabled="childModeBusy">
            <option :value="5">5 分钟</option>
            <option :value="10">10 分钟</option>
            <option :value="15">15 分钟</option>
            <option :value="20">20 分钟</option>
            <option :value="30">30 分钟</option>
          </select>
        </div>
        <div class="form-field">
          <span>授权绘本范围</span>
          <div class="child-book-range">
            <label v-for="book in childBookChoices" :key="book.storyVersionId">
              <input
                type="checkbox"
                :checked="childAllowedVersions.includes(book.storyVersionId)"
                :disabled="childModeBusy || book.storyVersionId === props.book?.storyVersionId"
                @change="toggleChildBook(book.storyVersionId)"
              >
              <span>{{ book.title }}</span>
            </label>
          </div>
          <small>当前正在阅读的绘本必须保留在授权范围内。</small>
        </div>
        <p class="child-handoff-modal-note">儿童端可能是竖版 Web、横版硬件，或在其他设备中使用受控会话；本桌面页只完成家长授权与交接。</p>
        <div class="modal-actions">
          <button class="secondary" type="button" :disabled="childModeBusy" @click="childModeOpen = false">取消</button>
          <button class="primary" type="button" :disabled="childModeBusy || !childAllowedVersions.length" @click="submitChildMode">
            {{ childModeBusy ? '正在开启…' : '开启儿童模式' }}
          </button>
        </div>
      </section>
    </div>
  </main>
  <main v-else class="reader-page page-width">
    <div class="empty-state"><div>
      <h2>阅读会话暂时不可用</h2>
      <p>{{ canRetryLoad ? '加载失败，请重试以继续本次阅读。' : '请返回绘本馆，登录并重新开始阅读。' }}</p>
      <button v-if="canRetryLoad" class="primary" type="button" @click="emit('retry-load')">重试加载</button>
      <button :class="canRetryLoad ? 'secondary' : 'primary'" type="button" @click="emit('library')">返回绘本馆</button>
    </div></div>
  </main>
</template>
