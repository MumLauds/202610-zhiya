<script setup>
import YayaLoading from '../components/YayaLoading.vue'
import { computed, nextTick, onUnmounted, reactive, ref, watch } from 'vue'
import { createClientEventId, describeApiError, mediaUrl } from '../api/client'
import {
  generationProgress, getGenerationJob, getIllustrationCapability, illustrationFailureLabel, illustrationPageLabel,
  retryGenerationPage,
} from '../api/storyWorkshop'
import AccountIcon from '../components/AccountIcon.vue'
import FreeCreationForm from '../components/FreeCreationForm.vue'
import WorkshopCreations from '../components/WorkshopCreations.vue'
import WorkshopGenerationJobs from '../components/WorkshopGenerationJobs.vue'
import reviewYaya from '../assets/yaya-onboarding/book.webp'
import celebrateYaya from '../assets/yaya-onboarding/complete.webp'

const props = defineProps({
  workshop: { type: Object, required: true },
  auth: { type: Object, required: true },
  activeProfile: { type: Object, default: null },
  sourceSessionId: { type: Number, default: null },
  embedded: Boolean,
  generateAction: { type: Function, required: true },
  retryGenerationAction: { type: Function, required: true },
  resetAction: { type: Function, required: true },
  approveAction: { type: Function, required: true },
  refreshApprovalAction: { type: Function, required: true },
  restoreDraftAction: { type: Function, required: true },
  openShelfAction: { type: Function, required: true },
  continueReadingAction: { type: Function, required: true },
})

const emit = defineEmits(['start-story', 'navigate'])

const ageOptions = [
  { value: 'AGE_3_4', label: '3–4 岁' },
  { value: 'AGE_4_5', label: '4–5 岁' },
  { value: 'AGE_5_6', label: '5–6 岁' },
]
const topicOptions = ['友谊', '勇气', '自然观察', '亲子依恋', '想象力', '生命成长']
const characterOptions = ['小兔', '小熊', '家人', '小狐狸', '小猫']
const sceneOptions = ['森林', '海边', '夜晚', '雨后花园', '山谷']
const toneOptions = ['温暖', '幽默', '奇幻', '冒险', '宁静']
const topicSymbols = ['❤️', '⛰️', '🌱', '🏠', '🪐', '⭐']
const sceneSymbols = ['🌳', '🌊', '🌙', '🌼', '⛰️']
const characterSymbols = { 小兔: '🐰', 小熊: '🐻', 家人: '🏠', 小狐狸: '🦊', 小猫: '🐱' }

function initialForm() {
  return {
    ageBand: props.activeProfile?.ageBand || 'AGE_4_5',
    topic: '友谊',
    characters: ['小兔'],
    scene: '森林',
    branching: true,
    illustrationMode: '',
    creativeBrief: '',
    tone: '',
    length: '',
  }
}

const form = reactive(initialForm())
const freeForm = reactive(initialForm())
const pending = props.workshop.pendingGeneration
const initialMode = pending?.creationMode === 'FREE' ? 'free' : 'quick'
if (pending) {
  const target = initialMode === 'free' ? freeForm : form
  for (const field of Object.keys(target)) {
    if (field in pending) target[field] = Array.isArray(pending[field]) ? [...pending[field]] : pending[field]
  }
  if (!target.illustrationMode) target.illustrationMode = pending.generateIllustrations ? 'AI' : 'TEMPLATE'
}
const studioMode = ref(pending || props.workshop.generationStatus !== 'idle' ? initialMode : 'home')
const studioTitle = ref(null)
const lastCreationMode = ref(initialMode)
const customCharacter = ref('')
const customCharacterOpen = ref(false)
const localError = ref('')
const confirmedPages = ref([])
const pageIndex = ref(0)
const freeSettingsFocused = ref(false)
const previewOnly = ref(false)
const approvalPanel = ref(null)
const approvedPanel = ref(null)
const reviewPages = ref(null)
const approvalHighlighted = ref(false)
const approvalNavigationError = ref('')
const approvalError = ref('')
const submittingApproval = ref(false)
const viewedImages = reactive(new Map())
const reviewMediaRevision = ref('')
const illustrationCapability = ref('CHECKING')
const redrawBusy = ref(null)
const errorPage = ref(null)
const redrawError = ref('')
let redrawRequest
onUnmounted(() => redrawRequest?.abort())

const continuation = computed(() => props.workshop.continuation)
const isContinuation = computed(() => Boolean(continuation.value))
const studioVisible = computed(() => !props.sourceSessionId && !isContinuation.value)
const isFree = computed(() => studioVisible.value && lastCreationMode.value === 'free')
const showStudioHome = computed(() => studioVisible.value && studioMode.value === 'home')
const fields = computed(() => isFree.value ? freeForm : form)
const illustrationHint = computed(() => {
  if (fields.value.illustrationMode === 'TEMPLATE') return '使用已审核的模板插画。'
  if (fields.value.illustrationMode === 'NONE') return '只生成新页正文。'
  if (illustrationCapability.value === 'CHECKING') return '正在检查 AI 插画服务状态。'
  if (illustrationCapability.value === 'NOT_CONFIGURED') return 'AI 插画服务尚未配置。可保存正文，插画页将留空。'
  if (illustrationCapability.value === 'CONFIGURED') return 'AI 插画服务已配置，尚无近期探测结果。'
  if (illustrationCapability.value === 'UNAVAILABLE') return '最近一次 AI 插画服务探测失败。'
  if (illustrationCapability.value !== 'AVAILABLE') return '暂时无法确认 AI 插画服务状态。'
  return '选择本次怎样配图。'
})
const previewTopic = computed(() => isFree.value ? '自由创作' : form.topic)
const displayedCharacters = computed(() => !studioVisible.value || customCharacterOpen.value
  ? [...new Set([...form.characters, ...characterOptions])] : form.characters)
const draft = computed(() => props.workshop.draft)
const needsNewDraft = computed(() => draft.value?.illustration?.reason === 'MISSING_STORY_ROLE'
  || draft.value?.illustrationPages?.some(page => page.reason === 'MISSING_STORY_ROLE'))
const illustrationResult = computed(() => {
  const illustration = draft.value?.illustration
  if (needsNewDraft.value) return illustrationFailureLabel.MISSING_STORY_ROLE
  if (illustration?.status === 'AI_GENERATED') return '故事已经写好，专属插画也准备好了。来逐页看看吧。'
  if (illustration?.status === 'INCOMPLETE') return '故事正文已保存，专属插画还没有全部生成。'
  if (illustration?.reason === 'NOT_CONFIGURED') return '故事已经写好啦！AI 插画暂不可用，这次先用绘本模板插图完成。'
  if (illustration?.reason === 'PROVIDER_UNAVAILABLE') return '故事已经写好啦！专属插画暂时没有生成成功，这次用了绘本模板插图。'
  if (illustration?.reason === 'CAST_MISMATCH') return '故事已经写好啦！这次的插画角色没有对齐，先用绘本模板插图。'
  if (illustration?.status === 'PARTIAL_FALLBACK') return '故事已经写好啦！有几页插画暂时没有生成成功，芽芽先为你准备了绘本插图。'
  if (illustration?.status === 'FALLBACK') return '故事已经写好啦！这次先用绘本模板插图。'
  return ''
})
const currentPage = computed(() => draft.value?.pages?.[pageIndex.value])
const incompleteArt = computed(() => draft.value?.illustration?.status === 'INCOMPLETE')
const illustrationPages = computed(() => new Map(
  (draft.value?.illustrationPages || draft.value?.illustration?.pages || []).map(page => [page.pageNumber, page]),
))
const approvedVersion = computed(() => props.workshop.approvedVersion)
const generationBusy = computed(() => ['running', 'checking'].includes(props.workshop.generationStatus))
const showJobDetails = ref(false)
watch(generationBusy, busy => { if (!busy) showJobDetails.value = false })
const generationUnknown = computed(() => props.workshop.generationStatus === 'unknown')
const generationEnded = computed(() => props.workshop.generationStatus === 'endedUnknown')
const reviewVisible = computed(() => Boolean(draft.value) && ['review', 'approved'].includes(props.workshop.generationStatus))
const formLocked = computed(() => generationBusy.value || generationUnknown.value || generationEnded.value || reviewVisible.value)
const showStudioResult = computed(() => formLocked.value || props.workshop.generationStatus === 'failed')
const studioStep = computed(() => isFree.value ? (showStudioResult.value ? 2 : Number(freeSettingsFocused.value)) : Number(showStudioResult.value))
const studioSteps = computed(() => isFree.value
  ? ['故事灵感', '补充设定', '生成故事', '绘本预览', '家长审核']
  : ['故事设定', '生成故事', '绘本预览', '家长审核'])
const submitLabel = computed(() => {
  if (generationBusy.value) return '正在生成故事草稿…'
  if (generationEnded.value) return '本次生成已结束'
  if (approvedVersion.value) return '本书已审核'
  if (reviewVisible.value) return '请先审核当前草稿'
  if (generationUnknown.value) return '确认生成结果'
  return isContinuation.value ? '生成续写草稿' : '生成原创草稿'
})
const continuationPageCount = computed(() => draft.value?.continuation?.sourceVisitedPageNumbers?.length
  || continuation.value?.session?.visitedPageNumbers?.length || 0)
const continuationCanBranch = computed(() => !isContinuation.value || continuationPageCount.value <= 3)
const continuationCanGenerate = computed(() => !isContinuation.value || continuationPageCount.value <= 5)
const resumePageNumber = computed(() => draft.value?.continuation?.resumePageNumber || continuation.value?.resumePageNumber || 1)
const draftCover = computed(() => draft.value?.coverRef || draft.value?.pages?.find((page) => page.imageRef)?.imageRef)
const pageByNumber = computed(() => new Map((draft.value?.pages || []).map((page) => [page.pageNumber, page])))
const branchesByPage = computed(() => {
  const groups = new Map()
  for (const branch of draft.value?.branches || []) {
    const items = groups.get(branch.fromPageNumber) || []
    items.push(branch)
    groups.set(branch.fromPageNumber, items)
  }
  return [...groups.entries()].map(([pageNumber, branches]) => ({ pageNumber, branches }))
})
const checks = computed(() => {
  const checks = draft.value?.checkResults || {}
  return [
    { key: 'structurePassed', label: '故事结构' },
    { key: 'safetyPassed', label: '内容安全' },
    { key: 'licensePassed', label: '配图许可' },
  ].map((item) => ({ ...item, passed: checks[item.key] === true }))
})
const allChecksPassed = computed(() => checks.value.every((item) => item.passed))
const pendingApproval = computed(() => draft.value?.status === 'PENDING_REVIEW' && props.workshop.generationStatus === 'review')
const alreadyApproved = computed(() => Boolean(approvedVersion.value) || draft.value?.status === 'APPROVED_PRIVATE')
const approvalBusy = computed(() => submittingApproval.value || props.workshop.approvalBusy)
const approvalNeedsRefresh = computed(() => props.workshop.approvalNeedsRefresh)
const approvalFailure = computed(() => approvalError.value || props.workshop.generationError)
const currentBranches = computed(() => branchesByPage.value.find(group => group.pageNumber === currentPage.value?.pageNumber)?.branches || [])
const hasDraftImages = computed(() => draft.value?.pages?.some(page => pageImage(page)))
const reviewedPageNumbers = computed(() => (draft.value?.pages || []).filter(page =>
  confirmedPages.value.includes(page.pageNumber) && !pageReviewIssue(page)).map(page => page.pageNumber))
const confirmedCount = computed(() => reviewedPageNumbers.value.length)
const reviewedAll = computed(() => confirmedCount.value > 0 && confirmedCount.value === draft.value?.pages?.length)
const currentPageIssue = computed(() => pageReviewIssue(currentPage.value))
const failedChecks = computed(() => checks.value.filter(item => !item.passed).map(item => item.label).join('、'))
const hasUnavailableArt = computed(() => draft.value?.pages?.some(page => ['missing', 'failed'].includes(pageImageState(page))))
const canConfirmPage = computed(() => pendingApproval.value && !approvalBusy.value && !redrawBusy.value
  && !needsNewDraft.value && !currentPageIssue.value)
const approvalBlock = computed(() => {
  if (!pendingApproval.value) return '当前草稿未进入待审核状态。'
  if (approvalNeedsRefresh.value) return '请先核对服务端的审核状态。'
  if (needsNewDraft.value) return '故事缺少所选角色的行动，请返回创作条件生成新草稿。'
  if (redrawBusy.value) return `第 ${redrawBusy.value} 页正在重新生成插画，请等待完成。`
  if (incompleteArt.value) return '还有插画未完成，请在对应页面补齐配图后再审核。'
  if (hasUnavailableArt.value) return '有页面的插画无法查看，请重新打开草稿检查配图。'
  if (!allChecksPassed.value) return `未通过检查：${failedChecks.value}。请返回创作条件调整。`
  if (!reviewedAll.value) return '请逐页检查并确认所有页面后再提交。'
  return ''
})
const approvalStatus = computed(() => {
  if (approvalNeedsRefresh.value) return approvalBusy.value ? '正在核对审核结果' : '审核结果待确认'
  if (approvalBusy.value) return '正在提交审核'
  if (approvalFailure.value) return '审核失败'
  if (needsNewDraft.value || !allChecksPassed.value) return '内容检查未通过'
  if (redrawBusy.value || pageImageState(currentPage.value) === 'loading') return '正在检查'
  if (incompleteArt.value || hasUnavailableArt.value) return '插画未完成'
  if (reviewedAll.value) return '全部页面已确认'
  return confirmedCount.value ? '部分页面已确认' : '待审核'
})
const selectedAge = computed(() => {
  const ageBand = draft.value?.ageBand || (isContinuation.value ? continuation.value.profile?.ageBand : fields.value.ageBand)
  return ageOptions.find(item => item.value === ageBand)?.label || '适龄范围'
})
watch(() => props.auth.authenticated && !showStudioHome.value, async (editing, _, onCleanup) => {
  if (!editing) return
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  illustrationCapability.value = 'CHECKING'
  try {
    const capability = await getIllustrationCapability(controller.signal)
    if (!controller.signal.aborted) illustrationCapability.value = capability?.status || 'UNKNOWN'
  } catch {
    if (!controller.signal.aborted) illustrationCapability.value = 'UNKNOWN'
  }
}, { immediate: true })

watch(() => props.activeProfile?.ageBand, (ageBand) => {
  if (studioVisible.value && !formLocked.value && ageOptions.some(age => age.value === ageBand)) {
    form.ageBand = ageBand
    freeForm.ageBand = ageBand
  }
})

watch([() => draft.value?.storyVersionId, () => draft.value?.versionNumber, () => draft.value?.illustrationReviewToken], () => {
  confirmedPages.value = []
  viewedImages.clear()
  reviewMediaRevision.value = createClientEventId('review-media')
  approvalError.value = ''
  approvalNavigationError.value = ''
  if (!redrawBusy.value) pageIndex.value = 0
  previewOnly.value = false
}, { immediate: true })

watch(() => continuationPageCount.value, (count) => {
  if (isContinuation.value && count > 3) form.branching = false
}, { immediate: true })

function toggleCharacter(character) {
  localError.value = ''
  if (form.characters.includes(character)) {
    if (form.characters.length === 1) {
      localError.value = '至少保留一个故事角色。'
      return
    }
    form.characters = form.characters.filter((item) => item !== character)
    return
  }
  if (form.characters.length >= 8) {
    localError.value = '最多同时使用 8 个角色。'
    return
  }
  form.characters = [...form.characters, character]
}

function addCharacter() {
  const value = customCharacter.value.trim()
  if (!value) return
  if (form.characters.includes(value)) {
    customCharacter.value = ''
    return
  }
  if (form.characters.length >= 8) {
    localError.value = '最多同时使用 8 个角色。'
    return
  }
  form.characters = [...form.characters, value]
  customCharacter.value = ''
  localError.value = ''
}

function submitGeneration() {
  localError.value = ''
  if (isFree.value && !freeForm.creativeBrief.trim()) {
    localError.value = '请写下你的故事灵感。'
    return
  }
  if (!isFree.value && (!form.topic || !form.scene || !form.characters.length)) {
    localError.value = '请完整选择主题、角色和场景。'
    return
  }
  if (!continuationCanGenerate.value) {
    localError.value = '已读页数已达到 6 页上限，不能继续生成。'
    return
  }
  if (!fields.value.illustrationMode) {
    localError.value = '请先选择一种插画方式。'
    return
  }
  return props.generateAction({
    ...fields.value,
    ...(isFree.value ? { creationMode: 'FREE' } : { characters: [...form.characters] }),
    branching: continuationCanBranch.value && fields.value.branching,
  })
}

async function selectMode(mode) {
  if (mode === 'home' && generationBusy.value) return
  studioMode.value = mode
  if (mode !== 'home') lastCreationMode.value = mode
  freeSettingsFocused.value = false
  localError.value = ''
  await nextTick()
  studioTitle.value?.focus()
}

async function showApproval() {
  approvalNavigationError.value = ''
  if (alreadyApproved.value) {
    approvalNavigationError.value = '这本绘本已经审核通过。'
    return
  }
  previewOnly.value = false
  approvalHighlighted.value = false
  await nextTick()
  const panel = approvalPanel.value
  if (!pendingApproval.value || !panel) {
    approvalNavigationError.value = '无法打开审核区。请从「我的创作」重新打开待审核草稿。'
    return
  }
  panel.scrollIntoView?.({ behavior: scrollBehavior(), block: 'center' })
  panel.focus({ preventScroll: true })
  approvalHighlighted.value = true
}

function scrollBehavior() {
  return window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth'
}

async function reviewAnotherPage(index) {
  pageIndex.value = index
  await nextTick()
  reviewPages.value?.scrollIntoView?.({ behavior: scrollBehavior(), block: 'nearest' })
}

async function submitApproval() {
  if (approvalBusy.value || approvalBlock.value) return
  submittingApproval.value = true
  approvalError.value = ''
  try {
    const saved = await props.approveAction([...reviewedPageNumbers.value])
    if (saved) await focusApprovedPanel()
    else if (!props.workshop.generationError) approvalError.value = '审核未完成，草稿和本次确认已保留，请重试。'
  } catch (error) {
    approvalError.value = describeApiError(error)
  } finally {
    submittingApproval.value = false
  }
}

async function refreshApproval() {
  approvalError.value = ''
  if (await props.refreshApprovalAction()) await focusApprovedPanel()
}

async function focusApprovedPanel() {
  await nextTick()
  approvedPanel.value?.scrollIntoView?.({ behavior: scrollBehavior(), block: 'center' })
  approvedPanel.value?.focus({ preventScroll: true })
}

function resetDraft() {
  const newStory = Boolean(approvedVersion.value)
  if (!props.resetAction()) return
  if (newStory) {
    Object.assign(form, initialForm())
    Object.assign(freeForm, initialForm())
    customCharacter.value = ''
    customCharacterOpen.value = false
  }
  confirmedPages.value = []
  localError.value = ''
}

function openShelf() {
  props.openShelfAction()
}

function startApprovedStory() {
  if (!approvedVersion.value) return
  emit('start-story', {
    ...approvedVersion.value,
    ageBand: approvedVersion.value.ageBand || fields.value.ageBand || props.activeProfile?.ageBand || '',
    topics: draft.value?.topics || [previewTopic.value],
  })
}

function pageImage(page) {
  if (page?.imageUrl) return page.imageUrl
  return reviewMediaUrl(page?.imageRef, 'reading')
}

function reviewMediaUrl(ref, variant) {
  const url = mediaUrl(ref, variant)
  // A redraw can replace the bytes behind the same authorized page reference.
  return url && pendingApproval.value ? `${url}&review=${reviewMediaRevision.value}` : url
}

function recordIllustration(event, state) {
  const image = event.currentTarget
  if (image.dataset.reviewMedia === reviewMediaRevision.value) viewedImages.set(image.getAttribute('src'), state)
}

function pageImageState(page) {
  if (!page) return null
  const url = pageImage(page)
  if (url) return viewedImages.get(url) || 'loading'
  const illustration = draft.value?.illustration
  if (illustration?.mode === 'NONE' || (draft.value?.continuation && page.pageNumber < resumePageNumber.value)
    || (!illustration && !hasDraftImages.value)) return 'text-only'
  return 'missing'
}

function pageReviewIssue(page) {
  if (!page?.text?.trim()) return '当前页缺少正文，请返回创作条件调整。'
  const artState = pageImageState(page)
  if (artState === 'loading') return '正在检查本页插画，请等配图加载完成。'
  if (artState === 'missing') return '当前页插画未完成，暂时无法确认。'
  if (artState === 'failed') return '当前页插画加载失败，请重新打开草稿后再核对。'
  return ''
}

async function redrawPage(pageNumber) {
  const current = draft.value
  if (redrawBusy.value || approvalBusy.value || !current?.jobId) return
  const controller = new AbortController()
  redrawRequest = controller
  redrawBusy.value = pageNumber
  errorPage.value = pageNumber
  redrawError.value = ''
  const deadline = Date.now() + 125000
  try {
    await retryGenerationPage(current.jobId, pageNumber, controller.signal)
    while (!controller.signal.aborted && draft.value === current && Date.now() < deadline) {
      const job = await getGenerationJob(current.jobId, controller.signal)
      if (job.phase !== 'IMAGE' && job.result && draft.value === current) {
        props.restoreDraftAction(job.result)
        await nextTick()
        confirmedPages.value = []
        return
      }
      await new Promise(resolve => setTimeout(resolve, 2000))
    }
    if (!controller.signal.aborted && draft.value === current) redrawError.value = '请到生成任务查看这一页的进度。'
  } catch (error) {
    if (!controller.signal.aborted && draft.value === current) redrawError.value = describeApiError(error)
  } finally {
    redrawBusy.value = null
  }
}

function branchTarget(branch) {
  return pageByNumber.value.get(branch.nextPageNumber)?.text || `第 ${branch.nextPageNumber} 页`
}
</script>

<template>
  <component :is="embedded ? 'section' : 'main'" class="workshop-page" :class="{ 'page-width': !embedded, 'studio-home': showStudioHome, 'studio-embedded': embedded }">
    <div v-if="showStudioHome" class="studio-landing">
      <div class="studio-desk">
        <header class="studio-home-intro">
          <div>
            <h1 ref="studioTitle" tabindex="-1">创作工坊</h1>
            <p>和孩子一起，把想象画成一本书。</p>
          </div>
          <img class="studio-home-art" src="/assets/atelier-desk.webp" alt="" width="565" height="136">
        </header>
        <div class="studio-entry-grid" aria-label="选择创作方式">
          <button class="studio-entry quick-entry" type="button" :disabled="formLocked && isFree" @click="selectMode('quick')">
            <span class="studio-entry-copy">
              <strong>快速创作</strong>
              <span>选主题、角色和场景，<br>写一本故事。</span>
              <AccountIcon name="chevron" />
            </span>
          </button>
          <button class="studio-entry free-entry" type="button" :disabled="formLocked && !isFree" @click="selectMode('free')">
            <span class="studio-entry-copy">
              <strong>自由创作</strong>
              <span>从一个灵感开始，<br>讲自己的故事。</span>
              <AccountIcon name="chevron" />
            </span>
          </button>
        </div>
        <WorkshopGenerationJobs v-if="auth.authenticated && auth.role === 'GUARDIAN'" :account-id="auth.accountId"
          @open-draft="opened => props.restoreDraftAction(opened) && selectMode(lastCreationMode)" />
      </div>
      <WorkshopCreations v-if="auth.authenticated && auth.role === 'GUARDIAN'" :account-id="auth.accountId" :current-draft-id="draft?.storyVersionId"
        :approved-version-id="approvedVersion?.storyVersionId"
        :review-disabled="generationBusy || generationUnknown || props.workshop.approvalBusy || props.workshop.switchBusy"
        :creation-disabled="formLocked" @start-creation="selectMode('quick')"
        @open-draft="opened => props.restoreDraftAction(opened) && selectMode(lastCreationMode)" />
    </div>

    <div v-else class="workshop-workspace">
      <header v-if="!reviewVisible" class="studio-flow-header">
        <button class="studio-back" type="button" :aria-label="studioVisible ? '返回创作工坊' : '返回绘本馆'" :disabled="generationBusy"
          @click="studioVisible ? selectMode('home') : emit('navigate', 'library')">
          <AccountIcon name="chevron" />
        </button>
        <h1 ref="studioTitle" tabindex="-1">{{ !studioVisible ? '续写绘本' : isFree ? '自由创作' : '快速创作' }}</h1>
        <ol class="studio-steps" aria-label="创作进度">
          <li v-for="(step, index) in studioSteps" :key="step"
            :aria-current="index === studioStep ? 'step' : undefined" :class="{ complete: index < studioStep }">
            <span aria-hidden="true">{{ index + 1 }}</span>{{ step }}
          </li>
        </ol>
      </header>
      <aside v-if="!props.workshop.reviewFromList" v-show="!showStudioResult" id="workshop-conditions" class="workshop-form-card" tabindex="-1">

        <YayaLoading
          v-if="sourceSessionId && !props.workshop.continuationError && (props.workshop.continuationLoading || !continuation)"
          class="continuation-loading" label="正在读取当前阅读进度与前文配图…" />
        <div v-else-if="props.workshop.continuationError" class="continuation-error" role="alert">
          <strong>暂时不能续写</strong>
          <p>{{ props.workshop.continuationError }}</p>
          <button class="secondary" type="button" @click="emit('navigate', 'library')">返回绘本馆</button>
        </div>

        <template v-else>
          <section v-if="isContinuation" class="continuation-card" aria-label="续写前文">
            <div class="continuation-card-art" aria-hidden="true">
              <span>{{ continuationPageCount }}</span>
              <small>页已读记录</small>
            </div>
            <div>
              <h3>前文会原样保留</h3>
              <p>本次续写使用源会话档案：{{ continuation.profile?.nickname || `档案 #${continuation.session.childProfileId}` }}。</p>
              <p>正文与已审核配图固定不变，新内容从第 {{ resumePageNumber }} 页接入。</p>
              <span class="branch-note" :class="{ warning: !continuationCanBranch }">
                {{ continuationCanBranch ? '这次仍可选择是否加入剧情分支' : '前文页数较多，续写将使用单线故事' }}
              </span>
            </div>
          </section>

          <form class="workshop-form studio-form" :class="{ locked: formLocked, 'is-free': isFree }" @submit.prevent="submitGeneration">
            <div class="studio-form-panel" @focusin="freeSettingsFocused = false">
              <FreeCreationForm v-if="isFree" v-model="freeForm.creativeBrief" :disabled="formLocked" />
              <template v-else>
                <fieldset v-if="!isContinuation" class="workshop-fieldset">
                  <legend>适读年龄</legend>
                  <div class="age-options">
                    <label v-for="age in ageOptions" :key="age.value" :class="{ selected: fields.ageBand === age.value }">
                      <input v-model="fields.ageBand" type="radio" name="workshop-age" :value="age.value" :disabled="formLocked">
                      <strong>{{ age.label }}</strong>
                    </label>
                  </div>
                </fieldset>

                <fieldset v-if="!isFree" class="workshop-fieldset">
                  <legend>故事主题</legend>
                  <div class="choice-row" :class="{ 'studio-tiles': studioVisible }">
                    <button
                      v-for="(topic, index) in topicOptions"
                      :key="topic"
                      class="choice-chip"
                      :class="{ selected: form.topic === topic }"
                    :aria-label="topic"
                      :aria-pressed="form.topic === topic"
                      type="button"
                      :disabled="formLocked"
                      @click="form.topic = topic"
                    ><span v-if="studioVisible" aria-hidden="true">{{ topicSymbols[index] }}</span>{{ topic }}</button>
                  </div>
                </fieldset>

                <fieldset v-if="!isFree" class="workshop-fieldset">
                  <legend>故事角色</legend>
                  <div class="choice-row">
                    <button
                      v-for="character in displayedCharacters"
                      :key="character"
                      class="choice-chip"
                      :class="{ selected: form.characters.includes(character) }"
                      :aria-pressed="form.characters.includes(character)"
                      type="button"
                      :disabled="formLocked"
                      @click="toggleCharacter(character)"
                    ><span v-if="characterSymbols[character]" aria-hidden="true">{{ characterSymbols[character] }}</span>{{ character }}</button>
                  </div>
                  <button v-if="studioVisible" class="custom-character-trigger" type="button" :disabled="formLocked"
                    :aria-expanded="customCharacterOpen" @click="customCharacterOpen = !customCharacterOpen">
                    <AccountIcon name="plus" /> 添加角色
                  </button>
                  <div v-if="!studioVisible || customCharacterOpen" class="custom-character">
                    <label for="workshop-character">添加自定义角色</label>
                    <div>
                      <input
                        id="workshop-character"
                        v-model="customCharacter"
                        maxlength="120"
                        placeholder="例如：戴黄帽子的小鸭"
                        :disabled="formLocked"
                        @keydown.enter.prevent="addCharacter"
                      >
                      <button class="secondary" type="button" :disabled="formLocked" @click="addCharacter">加入角色</button>
                    </div>
                  </div>
                </fieldset>

                <fieldset v-if="!isFree" class="workshop-fieldset">
                  <legend>故事场景</legend>
                  <div class="choice-row" :class="{ 'studio-tiles': studioVisible }">
                    <button
                      v-for="(scene, index) in sceneOptions"
                      :key="scene"
                      class="choice-chip"
                      :class="{ selected: form.scene === scene }"
                      :aria-pressed="form.scene === scene"
                      type="button"
                      :disabled="formLocked"
                      @click="form.scene = scene"
                    ><span v-if="studioVisible" aria-hidden="true">{{ sceneSymbols[index] }}</span>{{ scene }}</button>
                  </div>
                </fieldset>
              </template>
            </div>

            <div class="studio-form-panel" @focusin="freeSettingsFocused = true">
              <h2 v-if="isFree" class="studio-panel-title">基础设置</h2>
              <label v-if="isFree" class="studio-free-age">
                适读年龄
                <select v-model="freeForm.ageBand" :disabled="formLocked">
                  <option v-for="age in ageOptions" :key="age.value" :value="age.value">{{ age.label }}</option>
                </select>
              </label>
              <div v-if="studioVisible && !isFree" class="workshop-brief">
                <label for="workshop-quick-brief">故事灵感 <small>选填</small></label>
                <textarea id="workshop-quick-brief" v-model="form.creativeBrief" maxlength="200" rows="3"
                  :disabled="formLocked" placeholder="例如：小兔在森林里交到新朋友，一起寻找神秘的果实。" />
                <small class="brief-count">{{ form.creativeBrief.length }} / 200</small>
              </div>
              <template v-if="studioVisible && !isFree">
                <fieldset class="workshop-fieldset">
                  <legend>情感基调</legend>
                  <div class="choice-row">
                    <button v-for="tone in toneOptions" :key="tone" class="choice-chip" type="button"
                      :class="{ selected: fields.tone === tone }" :aria-pressed="fields.tone === tone"
                      :disabled="formLocked" @click="fields.tone = fields.tone === tone ? '' : tone">{{ tone }}</button>
                  </div>
                </fieldset>
                <fieldset class="workshop-fieldset">
                  <legend>故事长度</legend>
                  <div class="choice-row">
                    <button class="choice-chip" :class="{ selected: fields.length === 'SHORT' }" type="button"
                      :aria-pressed="fields.length === 'SHORT'" :disabled="formLocked"
                      @click="fields.length = 'SHORT'">短篇 · {{ fields.branching ? '5' : '4' }} 页</button>
                    <button class="choice-chip" :class="{ selected: fields.length === 'STANDARD' }" type="button"
                      :aria-pressed="fields.length === 'STANDARD'" :disabled="formLocked"
                      @click="fields.length = 'STANDARD'">标准篇 · 6 页</button>
                  </div>
                </fieldset>
              </template>
              <div v-if="isFree" class="studio-selects">
                <label>情感基调
                  <select v-model="fields.tone" :disabled="formLocked">
                    <option value="">随故事决定</option>
                    <option v-for="tone in toneOptions" :key="tone">{{ tone }}</option>
                  </select>
                </label>
                <label>故事长度
                  <select v-model="fields.length" :disabled="formLocked">
                    <option value="">自动安排</option>
                    <option value="SHORT">短篇 · {{ fields.branching ? '5' : '4' }} 页</option>
                    <option value="STANDARD">标准篇 · 6 页</option>
                  </select>
                </label>
              </div>
              <fieldset class="workshop-fieldset">
                <legend>剧情分支</legend>
                <div v-if="studioVisible && !isFree" class="choice-row">
                  <button v-for="option in [false, true]" :key="String(option)" class="choice-chip" type="button"
                    :class="{ selected: fields.branching === option }" :aria-pressed="fields.branching === option"
                    :disabled="formLocked" @click="fields.branching = option">{{ option ? '双路线（2 个选择）' : '单线故事' }}</button>
                </div>
                <label v-else class="branch-switch" :class="{ disabled: !continuationCanBranch }">
                  <input v-model="fields.branching" type="checkbox" :disabled="formLocked || !continuationCanBranch">
                  <span class="switch-track"><span /></span>
                  <span>
                    <strong>加入两个剧情选择</strong>
                    <small>{{ continuationCanBranch ? '孩子可以选一条路线，两条路线都会回到完整结局。' : '当前前文接近整本页数上限，这次保持单线。' }}</small>
                  </span>
                </label>
              </fieldset>

              <p v-if="localError || props.workshop.generationError" class="workshop-error" role="alert">
                {{ localError || props.workshop.generationError }}
              </p>
              <p v-if="!continuationCanGenerate" class="workshop-error" role="alert">
                已读内容已达到 6 页上限，当前会话不能继续续写。
              </p>

              <fieldset class="workshop-fieldset">
                <legend>插画方式</legend>
                <label v-for="[mode, label] in [['AI', 'AI 专属插画'], ['TEMPLATE', '使用审核过的模板插画'], ['NONE', '仅生成故事正文']]"
                  :key="mode" class="illustration-option" :class="{ selected: fields.illustrationMode === mode }">
                  <input v-model="fields.illustrationMode" name="workshop-illustration" type="radio" :value="mode"
                    :disabled="formLocked" aria-describedby="workshop-illustration-hint">
                  <strong>{{ label }}</strong>
                </label>
              </fieldset>
            </div>
            <div class="studio-form-footer">
              <button
                class="primary workshop-submit"
                type="submit"
                :disabled="generationBusy || generationEnded || reviewVisible || !continuationCanGenerate"
              >
                {{ submitLabel }} <AccountIcon v-if="studioVisible && !formLocked" name="chevron" />
              </button>
              <p id="workshop-illustration-hint" class="workshop-form-note">
                {{ illustrationHint }}
              </p>
            </div>
          </form>
        </template>
      </aside>

      <section v-if="showStudioResult" class="workshop-stage" aria-live="polite">
        <div v-if="generationBusy" class="workshop-state workshop-loading-state">
          <YayaLoading :mode="showJobDetails ? 'book' : 'overlay'" dismissible
            :label="props.workshop.generationJob ? generationProgress(props.workshop.generationJob) : '正在确认生成请求'"
            @dismiss="showJobDetails = true" />
          <p>{{ selectedAge }} · {{ previewTopic }}<template v-if="!isFree"> · {{ form.characters.join('、') }} · {{ form.scene }}</template></p>
          <ul v-if="props.workshop.generationJob?.pages?.length && props.workshop.generationJob?.phase === 'IMAGE'">
            <li v-for="item in props.workshop.generationJob.pages" :key="item.pageNumber">
              第 {{ item.pageNumber }} 页 · {{ illustrationPageLabel[item.status] }}
            </li>
          </ul>
          <small>可以离开本页，回来后在创作工坊查看任务进度。</small>
        </div>

        <div v-else-if="generationUnknown || generationEnded" class="workshop-state workshop-result-state">
          <span class="state-symbol">?</span>
          <p class="eyebrow">{{ generationEnded ? '生成请求已结束' : '生成结果待确认' }}</p>
          <h2>{{ generationEnded ? '无法确认本次生成结果' : '这次生成可能仍在处理中' }}</h2>
          <p>{{ props.workshop.generationError }}</p>
          <button v-if="generationEnded" class="primary" type="button" @click="resetDraft">结束本次创作</button>
          <button v-else class="primary" type="button" @click="props.retryGenerationAction()">确认生成结果</button>
        </div>

        <div v-else-if="props.workshop.generationStatus === 'failed'" class="workshop-state workshop-result-state error-state">
          <span class="state-symbol">!</span>
          <p class="eyebrow">这次没有生成草稿</p>
          <h2>故事暂时没有生成成功，请查看失败原因后重试。</h2>
          <p v-if="props.workshop.generationJob">任务 #{{ props.workshop.generationJob.jobId }}<template v-if="props.workshop.generationJob.errorCode"> · {{ props.workshop.generationJob.errorCode }}</template></p>
          <p>{{ props.workshop.generationError || '服务暂时不可用，请稍后再试。' }}</p>
          <button class="primary" type="button" @click="resetDraft">调整条件后重试</button>
        </div>

        <article v-else-if="reviewVisible" class="draft-review">
          <header class="draft-heading">
            <button class="studio-back" type="button" :aria-label="studioVisible ? '返回创作工坊' : '返回绘本馆'"
              @click="studioVisible ? selectMode('home') : emit('navigate', 'library')">
              <AccountIcon name="chevron" />
            </button>
            <div class="draft-heading-book">
              <img v-if="draftCover" class="draft-cover" :src="reviewMediaUrl(draftCover, 'thumbnail')" :alt="`${draft.title}封面`">
              <h1 ref="studioTitle" tabindex="-1">绘本预览<span>《{{ draft.title }}》</span></h1>
              <span class="draft-status" :class="{ approved: alreadyApproved }" role="status">{{ alreadyApproved ? '审核成功' : pendingApproval ? approvalStatus : '审核不可用' }}</span>
            </div>
            <div class="draft-heading-actions">
              <button class="secondary" type="button" :aria-pressed="previewOnly" @click="previewOnly = !previewOnly">
                <AccountIcon name="book" />{{ previewOnly ? '显示审核区' : '预览绘本' }}
              </button>
              <button v-if="!alreadyApproved" class="primary" type="button" @click="showApproval">
                <AccountIcon name="check" />前往家长审核
              </button>
            </div>
          </header>
          <p v-if="approvalNavigationError" class="workshop-error" role="alert">{{ approvalNavigationError }}</p>
          <p v-if="illustrationResult" class="workshop-form-note">{{ illustrationResult }}</p>

          <div v-if="draft.continuation || isContinuation" class="carried-prefix-note">
            <strong>前文已保留</strong>
            前 {{ continuationPageCount }} 个已读页面沿用原文和冻结配图；从第 {{ resumePageNumber }} 页开始是新增内容。
          </div>

          <div class="studio-review-layout" :class="{ 'preview-only': previewOnly }">
            <nav class="studio-thumbnails" aria-label="绘本页码">
              <button v-for="(page, index) in draft.pages" :key="page.pageNumber" type="button"
                :aria-label="`预览第 ${page.pageNumber} 页`" :aria-current="index === pageIndex ? 'page' : undefined"
                :aria-description="reviewedPageNumbers.includes(page.pageNumber) ? '本页已确认' : undefined"
                @click="pageIndex = index">
                <img v-if="pageImage(page)" :src="reviewMediaUrl(page.imageRef, 'thumbnail') || pageImage(page)" alt="" loading="lazy">
                <span>{{ page.pageNumber }}</span>
                <span v-if="reviewedPageNumbers.includes(page.pageNumber)" class="thumb-reviewed" aria-hidden="true">✓</span>
              </button>
            </nav>
            <div ref="reviewPages" class="review-pages">
              <article v-for="(page, index) in draft.pages" v-show="index === pageIndex" :key="page.pageNumber" class="review-page">
                <figure>
                  <img v-if="pageImage(page)" v-show="pageImageState(page) !== 'failed'" :key="reviewMediaRevision + ':' + pageImage(page)"
                    :data-review-media="reviewMediaRevision"
                    :loading="index === pageIndex ? 'eager' : 'lazy'" :src="pageImage(page)"
                    :alt="`第 ${page.pageNumber} 页${page.imageSource === 'AI_GENERATED' ? ' AI 插画' : '配图'}`"
                    @load="recordIllustration($event, 'ready')" @error="recordIllustration($event, 'failed')">
                  <div v-if="pageImageState(page) === 'failed'" class="missing-illustration">本页配图暂时无法显示。</div>
                  <div v-else-if="!pageImage(page)" class="missing-illustration">
                    <p v-if="redrawBusy === page.pageNumber" role="status">正在重新生成本页插画</p>
                    <p v-else-if="['PENDING', 'GENERATING'].includes(illustrationPages.get(page.pageNumber)?.status)" role="status">{{ illustrationPageLabel[illustrationPages.get(page.pageNumber).status] }}</p>
                    <p v-else-if="illustrationPages.get(page.pageNumber)?.reason === 'MISSING_STORY_ROLE'">本页故事缺少所选角色的行动</p>
                    <p v-else-if="illustrationPages.get(page.pageNumber)?.reason">这一页的插画暂时没有生成成功</p>
                    <p v-else>这一页没有配图</p>
                    <small v-if="illustrationPages.get(page.pageNumber)?.reason">第 {{ page.pageNumber }} 页 ·
                      {{ illustrationFailureLabel[illustrationPages.get(page.pageNumber).reason] || illustrationPages.get(page.pageNumber).reason }}
                    </small>
                    <button v-if="draft.jobId && illustrationPages.get(page.pageNumber)?.retryable"
                      class="secondary" type="button" :disabled="Boolean(redrawBusy) || approvalBusy" @click="redrawPage(page.pageNumber)">
                      {{ redrawBusy === page.pageNumber ? '正在重新生成…' : '重新生成这一页' }}
                    </button>
                    <small v-if="redrawError && errorPage === page.pageNumber" role="alert">{{ redrawError }}</small>
                  </div>
                  <span v-if="(draft.continuation || isContinuation) && page.pageNumber < resumePageNumber" class="page-origin">保留前文</span>
                  <span v-else-if="draft.continuation || isContinuation" class="page-origin new">续写内容</span>
                </figure>
                <div class="review-page-copy">
                  <span>第 {{ page.pageNumber }} 页<span v-if="page.imageSource === 'AI_GENERATED'"> · AI 插画</span>
                    <span v-else-if="page.imageSource === 'TEMPLATE'"> · 模板插画</span></span>
                  <p>{{ page.text }}</p>
                </div>
              </article>
              <div class="studio-page-controls">
                <button class="secondary" type="button" :disabled="pageIndex === 0" @click="pageIndex--">上一页</button>
                <span aria-live="polite">第 {{ draft.pages[pageIndex]?.pageNumber }} 页 / 共 {{ draft.pages.length }} 页</span>
                <button class="secondary" type="button" :disabled="pageIndex === draft.pages.length - 1" @click="pageIndex++">下一页</button>
                <button v-if="pendingApproval && !previewOnly" class="secondary" type="button" @click="showApproval">核对本页</button>
              </div>
            </div>
            <aside v-if="!previewOnly" class="studio-review-side" aria-label="草稿内容与审核">
              <section class="studio-review-copy">
                <h2>本页正文</h2>
                <p>{{ currentPage?.text }}</p>
              </section>
              <div v-if="props.workshop.generationStatus === 'review'" class="check-strip" aria-label="内容检查结果">
                <span v-for="check in checks" :key="check.key" :class="{ passed: check.passed }">
                  <b>{{ check.passed ? '✓' : '!' }}</b>{{ check.label }}{{ check.passed ? '通过' : '待确认' }}
                </span>
              </div>

              <section v-if="pendingApproval" ref="approvalPanel" tabindex="-1" class="approval-panel" aria-label="家长审核"
                :class="{ 'approval-highlight': approvalHighlighted }" @animationend.self="approvalHighlighted = false">
                <div class="approval-yaya">
                  <img :src="reviewYaya" width="56" height="56" alt="">
                  <div>
                    <h3>我们一起检查每一页吧！</h3>
                    <p>审核通过后，绘本会加入私人书架。</p>
                  </div>
                </div>
                <label class="approval-progress">已审核 {{ confirmedCount }}/{{ draft.pages.length }} 页
                  <progress :value="confirmedCount" :max="draft.pages.length || 1"></progress>
                </label>
                <section class="branch-review" aria-label="本页剧情分支">
                  <h4>第 {{ currentPage?.pageNumber }} 页</h4>
                  <p>阅读正文，核对配图中的出场角色和动作。</p>
                  <p v-if="pageImageState(currentPage) === 'text-only'">本页为无配图的正文页，请核对正文和角色。</p>
                  <p v-if="!currentBranches.length">本页没有剧情分支。</p>
                  <ul v-else class="approval-branches">
                    <li v-for="branch in currentBranches" :key="branch.branchId" class="branch-option">
                      <strong>{{ branch.choiceLabel }} · 转到第 {{ branch.nextPageNumber }} 页</strong>
                      <span>{{ branchTarget(branch) }}</span>
                    </li>
                  </ul>
                </section>
                <label class="approval-check">
                  <input v-model="confirmedPages" :value="currentPage?.pageNumber" type="checkbox" :disabled="!canConfirmPage">
                  <span>我已核对第 {{ currentPage?.pageNumber }} 页的正文、配图、出场角色和剧情分支</span>
                </label>
                <p v-if="currentPageIssue" role="status">{{ currentPageIssue }}</p>
                <div class="approval-page-controls" role="group" aria-label="审核翻页">
                  <button class="secondary" type="button" :disabled="pageIndex === 0" @click="reviewAnotherPage(pageIndex - 1)">审核上一页</button>
                  <button class="secondary" type="button" :disabled="pageIndex >= draft.pages.length - 1" @click="reviewAnotherPage(pageIndex + 1)">审核下一页</button>
                </div>
                <p v-if="approvalBlock" class="approval-reason">{{ approvalBlock }}</p>
                <p v-if="approvalFailure && !approvalBusy" class="workshop-error" role="alert">{{ approvalFailure }}</p>
                <button v-if="approvalNeedsRefresh" class="secondary approval-refresh" type="button" :disabled="approvalBusy" @click="refreshApproval">
                  {{ approvalBusy ? '正在核对审核结果…' : '核对审核结果' }}
                </button>
                <button
                  class="primary"
                  type="button"
                  :disabled="approvalBusy || Boolean(approvalBlock)"
                  @click="submitApproval"
                >
                  {{ approvalBusy && !approvalNeedsRefresh ? '正在审核并保存…' : '审核通过并加入私人书架' }}
                </button>
              </section>

              <section v-else-if="approvedVersion" ref="approvedPanel" tabindex="-1" class="approved-panel" :data-status="approvedVersion.status">
                <div>
                  <div class="approval-yaya">
                    <img :src="celebrateYaya" width="56" height="56" alt="">
                    <h2 role="status">审核成功，故事已经可以阅读了</h2>
                  </div>
                  <p v-if="draft.continuation">
                    已审核版本保留前 {{ continuationPageCount }} 个阅读页面，并从第 {{ draft.continuation.resumePageNumber }} 页继续。
                  </p>
                  <p v-else>
                    《{{ draft.title }}》已加入你的私人书架。
                  </p>
                </div>
                <div class="approved-actions">
                  <button
                    v-if="draft.continuation"
                    class="primary"
                    type="button"
                    :disabled="props.workshop.switchBusy"
                    @click="props.continueReadingAction()"
                  >
                    {{ props.workshop.switchBusy ? '正在切换到续写阅读…' : `从第 ${draft.continuation.resumePageNumber} 页继续阅读` }}
                  </button>
                  <slot v-else-if="embedded && !activeProfile" name="reading-profile" :version-id="approvedVersion.storyVersionId" />
                  <button v-else class="primary" type="button" @click="startApprovedStory">开始阅读这本绘本</button>
                  <button class="secondary" type="button" :disabled="props.workshop.shelfBusy" @click="openShelf">
                    {{ props.workshop.shelfBusy ? '正在读取书架…' : props.workshop.shelfError ? '重试读取私人书架' : '查看私人书架' }}
                  </button>
                </div>
                <p v-if="props.workshop.shelfError" class="workshop-error" role="alert">{{ props.workshop.shelfError }}</p>
                <p v-if="props.workshop.switchError" class="workshop-error" role="alert">{{ props.workshop.switchError }}</p>
              </section>
              <button v-if="!approvedVersion || !isContinuation" class="secondary draft-reset" type="button"
                :disabled="approvalBusy || Boolean(redrawBusy)" @click="resetDraft">
                {{ approvedVersion ? '再创作一本' : '返回创作条件' }}
              </button>
              <p v-if="pendingApproval" class="approval-reason">草稿会保留，可从「我的创作」重新打开。</p>
            </aside>
          </div>
          <section v-if="(previewOnly || alreadyApproved) && branchesByPage.length" class="branch-review" aria-labelledby="branch-review-title">
            <h2 id="branch-review-title">剧情分支</h2>
            <div v-for="group in branchesByPage" :key="group.pageNumber" class="branch-group">
              <div v-for="branch in group.branches" :key="branch.branchId" class="branch-option">
                <span class="branch-label">{{ branch.choiceLabel }}</span>
                <strong>进入第 {{ branch.nextPageNumber }} 页</strong>
                <p>{{ branchTarget(branch) }}</p>
                <small>{{ branch.reviewStatus === 'PENDING' ? '等待家长审核' : '已审核' }}</small>
              </div>
            </div>
          </section>
        </article>
        <p v-if="approvalNavigationError && !reviewVisible" class="workshop-error" role="alert">{{ approvalNavigationError }}</p>
      </section>
    </div>
  </component>
</template>

<style scoped src="./WorkshopPage.css"></style>
