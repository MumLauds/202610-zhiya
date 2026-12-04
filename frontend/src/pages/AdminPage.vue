<script setup>
import YayaLoading from '../components/YayaLoading.vue'
import { vModalFocus } from '../components/modalFocus'
import { computed, onUnmounted, reactive, ref } from 'vue'
import { describeApiError, mediaUrl } from '../api/client'
import { readAdmin, saveEditionReview } from '../api/admin'
import { adminAges, adminDate, adminStatuses } from '../data/adminSections'

const props = defineProps({
  section: { type: String, default: 'storybooks' },
  admin: { type: Object, required: true },
  createStoryAction: { type: Function, required: true },
  setStoryStatusAction: { type: Function, required: true },
  createKnowledgeAction: { type: Function, required: true },
  updateKnowledgeAction: { type: Function, required: true },
})

const emit = defineEmits(['more', 'filter'])
const emptyStoryForm = {
  storybookId: null,
  source: null,
  coverRef: '',
  title: '',
  ageBand: 'AGE_4_5',
  topics: '',
  licenseNote: '',
  pagesText: '',
  pageRoutes: '',
  imageRefs: '',
  branches: '',
}
const storyForm = reactive({ ...emptyStoryForm })
const knowledgeForm = reactive({
  itemKey: '',
  title: '',
  sourceTitle: '',
  sourceReference: '',
  locator: '',
  ageBand: '',
  topicTags: '',
  taskTypes: 'GUIDANCE',
  content: '',
  status: 'DRAFT',
})
const revising = ref(null)
const revisionForm = reactive({ content: '', status: 'DRAFT' })
const localError = ref('')
const filters = reactive({ query: '', topic: '', ageBand: '', status: '', versionNumber: '', task: '', itemKey: '', ...props.admin.filters?.[props.section] })
const editionStages = { ASSESSMENT: '待评估', SCRIPT: '脚本中', ART: '出图中', REVIEW: '审核中' }
const bookDetail = ref(null)
const editionStageLabel = computed(() => {
  const book = bookDetail.value
  if (!book?.editionReview) return ''
  if (book.status === 'RETIRED') return '已归档'
  if (book.status === 'WITHDRAWN') return '已撤回'
  if (book.editionReview.previousVersionId && book.status === 'PUBLISHED') return '已上线'
  return editionStages[book.editionReview.workStage]
})
const detailLoading = ref(false)
const confirmAction = ref(null)
const createStoryPanel = ref(null)
const knowledgeDetail = ref(null)
const history = ref([])
const historyError = ref('')
const pagePreviews = ref({})
const reviewForm = reactive({ qualityGrade: '', workStage: 'ASSESSMENT', reviewNotes: '' })
const reviewBusy = ref(false)
const reviewError = ref('')
const checkedPages = ref([])
const currentEdition = computed(() => history.value.find(v => v.status === 'PUBLISHED'))
const upgradeDraft = computed(() => bookDetail.value?.isTeamOriginal && bookDetail.value.versionNumber > 1
  && ['DRAFT', 'PENDING_REVIEW'].includes(bookDetail.value.status))
const reviewReady = computed(() => {
  const review = bookDetail.value?.editionReview
  return review?.qualityGrade === 'A' && review.workStage === 'REVIEW' && !!review.reviewNotes?.trim()
})
const unsavedReview = computed(() => {
  const saved = bookDetail.value?.editionReview
  return saved && Object.keys(reviewForm).some(key => reviewForm[key] !== saved[key])
})
const rollbackHint = computed(() => {
  const book = bookDetail.value
  if (!book?.isTeamOriginal || book.status !== 'RETIRED') return ''
  if (unsavedReview.value) return '请先保存已修改的审核记录。'
  if (book.versionNumber > 1 && !book.isLegacyPublishedEdition && !book.editionReview?.previousVersionId) return '升级来源缺失，请核对版本记录。'
  if ((book.versionNumber > 1 || !currentEdition.value) && !reviewReady.value) return '请先保存 A 级、审核中及审核说明。'
  return ''
})
const publishHint = computed(() => {
  if (!upgradeDraft.value || historyError.value) return ''
  const saved = bookDetail.value.editionReview
  const source = history.value.find(v => v.storyVersionId === saved?.previousVersionId)
  if (!currentEdition.value && !bookDetail.value.isRecoveryDraft) return '请从已撤回版本创建恢复草稿并重新审核。'
  if (!source || source.status !== (currentEdition.value ? 'PUBLISHED' : 'WITHDRAWN')) return '升级来源已变化，请重新核对版本历史。'
  if (!reviewReady.value) return '发布前须保存 A 级、审核中及审核说明。'
  if (unsavedReview.value) return '请先保存已修改的审核记录。'
  if (checkedPages.value.length !== bookDetail.value.pages.length) return `已确认 ${checkedPages.value.length} / ${bookDetail.value.pages.length} 页，请逐页核对正文和插画。`
  return ''
})
let previewRequest

function applyFilters() {
  const { query, topic, ageBand, status, versionNumber, task, itemKey } = filters
  emit('filter', props.section, {
    query: query.trim(), topic: topic.trim(), ageBand, status,
    ...(props.section === 'storybooks' ? { versionNumber } : { task, itemKey }),
  })
}

async function inspectBook(story) {
  previewRequest?.abort()
  const controller = new AbortController()
  previewRequest = controller
  bookDetail.value = { ...story, pages: [], branches: [] }
  localError.value = ''
  detailLoading.value = true
  history.value = []
  historyError.value = ''
  pagePreviews.value = {}
  checkedPages.value = []
  reviewBusy.value = false
  reviewError.value = ''
  let detail
  try {
    detail = await readAdmin('story-versions/' + story.storyVersionId, {}, controller.signal)
    if (detail.isTeamOriginal) {
      const versions = []
      const pageSize = 50
      for (let page = 1; !controller.signal.aborted; page++) {
        const result = await readAdmin('original-editions', { storybookId: detail.storybookId, page, pageSize }, controller.signal)
        versions.push(...result.items)
        if (result.items.length < pageSize) break
      }
      if (controller.signal.aborted) return
      const entry = versions.find(v => v.storyVersionId === detail.storyVersionId)
      if (!entry) throw new Error('版本历史已变化，请重新打开详情。')
      history.value = versions
      Object.assign(reviewForm, { qualityGrade: entry.qualityGrade || '', workStage: entry.workStage, reviewNotes: entry.reviewNotes || '' })
    }
    if (!controller.signal.aborted) bookDetail.value = detail
  } catch (cause) {
    if (controller.signal.aborted) return
    if (detail) {
      bookDetail.value = detail
      historyError.value = describeApiError(cause)
    } else {
      localError.value = describeApiError(cause)
      bookDetail.value = null
    }
  } finally {
    if (!controller.signal.aborted) detailLoading.value = false
  }
}

function pagePreview(pageNumber, loaded) {
  pagePreviews.value[pageNumber] = loaded
  if (!loaded) checkedPages.value = checkedPages.value.filter(number => number !== pageNumber)
}

function closeBook() {
  previewRequest?.abort()
  bookDetail.value = null
  detailLoading.value = false
}
onUnmounted(closeBook)

async function saveReview() {
  const book = bookDetail.value
  const request = previewRequest
  if (reviewBusy.value || !book) return
  reviewBusy.value = true
  reviewError.value = ''
  try {
    await saveEditionReview(book.storyVersionId, { ...reviewForm })
    if (!request.signal.aborted) await inspectBook(book)
  } catch (cause) {
    if (!request.signal.aborted) reviewError.value = describeApiError(cause)
  } finally {
    if (!request.signal.aborted) reviewBusy.value = false
  }
}

function confirmEditionChange(rollback) {
  const book = bookDetail.value
  const current = currentEdition.value
  if (historyError.value || !history.value.length || props.admin.busy) return
  const verification = { expectedCurrentVersionId: current?.storyVersionId ?? null }
  if (!rollback) verification.reviewedPageNumbers = [...checkedPages.value]
  confirmAction.value = {
    label: current ? (rollback ? '回切版本' : '审核并发布') : '恢复上架',
    resource: current
      ? `《${book.title}》将由 v${current.versionNumber}（#${current.storyVersionId}）切换为 v${book.versionNumber}（#${book.storyVersionId}）。`
      : `《${book.title}》当前没有发布版，将上架 v${book.versionNumber}（#${book.storyVersionId}）。`,
    source: current ? '当前版将归档；已有阅读会话继续使用原版本。' : '此前撤回的版本继续下架。',
    run: async () => {
      const saved = await props.setStoryStatusAction(book.storyVersionId, 'PUBLISHED', verification)
      if (saved && bookDetail.value?.storyVersionId === book.storyVersionId) await inspectBook(book)
      return saved
    },
  }
}

function newEdition() {
  const book = bookDetail.value
  let pageBreak = '---'
  while (book.pages.some(page => page.text.split(/\r?\n/).includes(pageBreak))) pageBreak += '-'
  Object.assign(storyForm, {
    source: book.isTeamOriginal ? {
      title: book.title, versionNumber: book.versionNumber, previousVersionId: book.storyVersionId,
      pageBreak, recovering: book.status === 'WITHDRAWN',
    } : null,
    coverRef: book.isTeamOriginal ? book.upgradeCoverRef || '' : '',
    storybookId: book.storybookId, title: book.title, ageBand: book.ageBand || 'AGE_4_5',
    topics: book.topics.join('、'), licenseNote: book.licenseNote,
    pagesText: book.isTeamOriginal ? book.pages.map(page => page.text).join(`\n${pageBreak}\n`) : book.pages.map(page => page.text.replace(/\s*\n\s*/g, ' ')).join('\n'),
    imageRefs: book.isTeamOriginal ? book.pages.map(page => page.sourceImageRef || '').join('\n') : '',
    pageRoutes: book.pages.map(page => [page.pageNumber, page.defaultNextPageNumber].filter(n => n != null).join(',')).join('\n'),
    branches: book.branches.map(branch => [branch.fromPageNumber, branch.nextPageNumber, branch.choiceLabel].join(',')).join('\n'),
  })
  closeBook()
  if (createStoryPanel.value) createStoryPanel.value.open = true
}

async function confirmChange() {
  const change = confirmAction.value
  if (!change || props.admin.busy) return
  const saved = await change.run()
  if (saved) {
    confirmAction.value = null
    if (Object.values(filters).some(Boolean)) applyFilters()
  }
}

const sectionError = computed(() => props.section === 'knowledge' ? props.admin.knowledgeError : props.admin.error)
const sectionLoading = computed(() => props.section === 'knowledge' ? props.admin.loading : props.admin.storiesLoading)
const currentItems = computed(() => props.section === 'knowledge'
  ? props.admin.knowledgeItems
  : props.admin.storyVersions)
const libraryBooks = computed(() => {
  const books = new Map(props.admin.storyVersions.filter(story => !story.isTeamOriginal).map(story => [story.storybookId, story.title]))
  if (storyForm.storybookId && !books.has(storyForm.storybookId)) books.set(storyForm.storybookId, storyForm.title)
  return [...books]
})

function splitList(value) {
  return [...new Set(String(value).split(/[,，、\n]/).map((item) => item.trim()).filter(Boolean))]
}

function splitPages(value) {
  return String(value).split(/\n\s*\n|\n/).map((item) => item.trim()).filter(Boolean)
}

async function createStory() {
  localError.value = ''
  const pages = storyForm.source
    ? storyForm.pagesText.split(new RegExp('^' + storyForm.source.pageBreak + '\\r?$', 'm')).map(text => text.trim())
    : splitPages(storyForm.pagesText)
  if (pages.some(text => !text)) {
    localError.value = '请为每一页填写正文。'
    return
  }
  const imageRefs = storyForm.imageRefs.split(/\r?\n/).map((ref) => ref.trim())
  if (!storyForm.title.trim() || !storyForm.licenseNote.trim() || !pages.length) {
    localError.value = '请填写标题、许可依据和至少一页正文。'
    return
  }
  const routeText = storyForm.pageRoutes.trim()
  const routes = routeText ? routeText.split(/\r?\n/).map(line => line.split(/[,，]/).map(Number)) : []
  if (routes.length > pages.length || routes.some(route => route.length > 2
      || route.some(n => !Number.isSafeInteger(n) || n < 1))) {
    localError.value = '请按正文顺序填写页码及默认下一页。终点只填页码，路径行数不能超过正文页数。'
    return
  }
  let lastPage = routes.reduce((max, [pageNumber]) => Math.max(max, pageNumber), 0)
  for (let i = routes.length; i < pages.length; i++) {
    lastPage += 1
    routes.push(i + 1 < pages.length ? [lastPage, lastPage + 1] : [lastPage])
  }
  const payload = {
    ...(storyForm.storybookId ? { storybookId: storyForm.storybookId } : {}),
    ...(storyForm.source ? { upgrade: {
      previousVersionId: storyForm.source.previousVersionId, coverRef: storyForm.coverRef.trim(),
      ...(storyForm.source.recovering ? { expectedCurrentVersionId: null } : {}),
    } } : {}),
    title: storyForm.title.trim(),
    ageBand: storyForm.ageBand,
    topics: splitList(storyForm.topics),
    licenseNote: storyForm.licenseNote.trim(),
    pages: pages.map((text, index) => ({
      pageNumber: routes[index][0],
      text,
      imageRef: imageRefs[index] || 'none',
      defaultNextPageNumber: routes[index][1] ?? null,
    })),
    branches: splitPages(storyForm.branches).map(line => {
      const [, from, next, label = ''] = line.match(/^([^,，]*)[,，]([^,，]*)[,，](.*)$/) || []
      return { fromPageNumber: Number(from), nextPageNumber: Number(next), choiceLabel: label.trim() }
    }),
  }
  if (!payload.topics.length) {
    localError.value = '请至少填写一个主题。'
    return
  }
  if (payload.branches.some(branch => !Number.isSafeInteger(branch.fromPageNumber) || branch.fromPageNumber < 1
      || !Number.isSafeInteger(branch.nextPageNumber) || branch.nextPageNumber < 1 || !branch.choiceLabel)) {
    localError.value = '每行分支须填写起始页、目标页和选项文字。'
    return
  }
  if (await props.createStoryAction(payload)) {
    Object.assign(storyForm, emptyStoryForm)
    if (Object.values(filters).some(Boolean)) applyFilters()
  }
}

async function createKnowledge() {
  localError.value = ''
  const payload = {
    itemKey: knowledgeForm.itemKey.trim(),
    title: knowledgeForm.title.trim(),
    sourceTitle: knowledgeForm.sourceTitle.trim(),
    sourceReference: knowledgeForm.sourceReference.trim(),
    locator: knowledgeForm.locator.trim(),
    ageBand: knowledgeForm.ageBand || null,
    topicTags: splitList(knowledgeForm.topicTags),
    taskTypes: splitList(knowledgeForm.taskTypes),
    content: knowledgeForm.content.trim(),
    status: knowledgeForm.status,
  }
  if (!payload.itemKey || !payload.title || !payload.sourceTitle || !payload.sourceReference
      || !payload.locator || !payload.topicTags.length || !payload.taskTypes.length || !payload.content) {
    localError.value = '请填写知识标识、标题、来源、标签和正文。'
    return
  }
  if (await props.createKnowledgeAction(payload)) {
    Object.assign(knowledgeForm, {
      itemKey: '', title: '', sourceTitle: '', sourceReference: '', locator: '',
      ageBand: '', topicTags: '', taskTypes: 'GUIDANCE', content: '', status: 'DRAFT',
    })
    if (Object.values(filters).some(Boolean)) applyFilters()
  }
}

function openRevision(item) {
  revising.value = item
  revisionForm.content = item.content
  revisionForm.status = 'DRAFT'
  localError.value = ''
}

async function saveRevision() {
  if (!revising.value || !revisionForm.content.trim()) return
  const saved = await props.updateKnowledgeAction(revising.value.knowledgeItemId, {
    content: revisionForm.content.trim(),
    status: revisionForm.status,
  })
  if (saved) {
    revising.value = null
    if (Object.values(filters).some(Boolean)) applyFilters()
  }
}
</script>

<template>
  <section class="management-editorial">
    <form class="management-filters" @submit.prevent="applyFilters">
      <label>搜索<input v-model="filters.query" maxlength="200" :placeholder="section === 'knowledge' ? '标题、标识或正文' : '绘本标题'"></label>
      <label>主题<input v-model="filters.topic" maxlength="120" placeholder="完整主题标签"></label>
      <label>年龄段<select v-model="filters.ageBand"><option value="">全部</option><option v-for="(label, key) in adminAges" :key="key" :value="key">{{ label }}</option></select></label>
      <label>状态<select v-model="filters.status"><option value="">全部</option>
        <option v-for="status in (section === 'knowledge' ? ['DRAFT', 'APPROVED', 'RETIRED'] : ['DRAFT', 'PENDING_REVIEW', 'PUBLISHED', 'RETIRED', 'WITHDRAWN', 'CHECK_FAILED'])"
                :key="status" :value="status">{{ adminStatuses[status] }}</option></select></label>
      <label v-if="section === 'storybooks'">版本<input v-model="filters.versionNumber" type="number" min="1" max="9007199254740991"></label>
      <label v-else>任务类型<select v-model="filters.task"><option value="">全部</option><option>GUIDANCE</option><option>RETRIEVAL</option><option>SAFETY</option></select></label>
      <button type="submit" class="secondary" :disabled="sectionLoading || admin.busy">查询</button>
      <button v-if="filters.itemKey" type="button" class="secondary" @click="filters.itemKey = ''; applyFilters()">清除版本历史筛选</button>
    </form>

    <p v-if="sectionError || localError" class="form-error" role="alert">{{ sectionError || localError }}</p>
    <YayaLoading v-if="sectionLoading" class="admin-loading" label="正在读取内容…" />

    <template v-if="section === 'storybooks'">
      <section class="admin-toolbar">
        <div><strong>资料库绘本版本</strong><span>{{ currentItems.length }} 个版本</span></div>
        <details ref="createStoryPanel" class="admin-create-panel">
          <summary class="primary">＋ 新建绘本草稿</summary>
          <form class="admin-form" @submit.prevent="createStory">
            <label class="form-field"><span>所属绘本</span><select v-model="storyForm.storybookId" :disabled="!!storyForm.source">
              <option :value="null">新建绘本</option>
              <option v-for="[id, title] in libraryBooks" :key="id" :value="id">{{ title }}（新增版本）</option>
            </select></label>
            <template v-if="storyForm.source">
              <p class="admin-wide">升级来源：《{{ storyForm.source.title }}》 · v{{ storyForm.source.versionNumber }}（#{{ storyForm.source.previousVersionId }}）</p>
              <label class="form-field admin-wide"><span>已授权的封面</span><input v-model.trim="storyForm.coverRef" required placeholder="素材库内的相对图片路径"></label>
              <button class="secondary" type="button" @click="Object.assign(storyForm, emptyStoryForm); createStoryPanel.open = false">退出升级建稿</button>
            </template>
            <label class="form-field"><span>标题</span><input v-model="storyForm.title" maxlength="120" placeholder="例如：纸船停在哪里"></label>
            <label class="form-field"><span>适龄</span>
              <select v-model="storyForm.ageBand">
                <option value="AGE_3_4">3～4 岁</option>
                <option value="AGE_4_5">4～5 岁</option>
                <option value="AGE_5_6">5～6 岁</option>
              </select>
            </label>
            <label class="form-field"><span>主题标签</span><input v-model="storyForm.topics" placeholder="互助，自然观察"></label>
            <label class="form-field"><span>许可依据</span><input v-model="storyForm.licenseNote" maxlength="500" placeholder="自制或明确授权依据"></label>
            <label class="form-field admin-wide"><span>页面正文</span>
              <small v-if="storyForm.source">将 {{ storyForm.source.pageBreak }} 单独写一行以分页，页内可自由换行。</small>
              <textarea v-model="storyForm.pagesText" rows="7" :placeholder="storyForm.source ? '填写绘本正文' : '每行一页正文。'"></textarea>
            </label>
            <label class="form-field admin-wide"><span>已授权的内页图</span><textarea v-model="storyForm.imageRefs" rows="3" placeholder="每行填写素材库内的相对图片路径。草稿可留空，发布前每页都须有图。"></textarea></label>
            <label class="form-field admin-wide"><span>分支选项（可选）</span><textarea v-model="storyForm.branches" rows="3" placeholder="每行输入起始页、目标页和选项文字，用逗号分隔，例如 1,3,去湖边。"></textarea></label>
            <label class="form-field admin-wide"><span>默认翻页路径（可选）</span><textarea v-model="storyForm.pageRoutes" rows="3" placeholder="对应每行正文填写页码和默认下一页，如 1,3。终点只填页码。末尾未填写的页按顺序编号并连接。"></textarea></label>
            <button class="primary" type="submit" :disabled="sectionLoading || admin.busy">{{ admin.busy ? '正在创建…' : '创建草稿' }}</button>
          </form>
        </details>
      </section>

      <div v-if="currentItems.length" class="management-scroll" role="region" tabindex="0" aria-label="馆藏绘本版本">
        <table class="management-table">
          <thead><tr><th>封面</th><th>绘本标题</th><th>主题</th><th>适龄</th><th>页数</th><th>状态</th><th>许可依据</th><th>创建 / 审核</th><th>操作</th></tr></thead>
          <tbody><tr v-for="story in currentItems" :key="story.storyVersionId">
            <td><span v-if="story.coverUnavailable">封面暂不可用</span><img v-else-if="story.coverRef || story.pages?.[0]?.imageRef" :src="mediaUrl(story.coverRef || story.pages[0].imageRef)" alt="" loading="lazy"><span v-else>—</span></td>
            <td><strong>{{ story.title }}</strong><br><small>v{{ story.versionNumber }} · #{{ story.storyVersionId }}</small></td>
            <td>{{ story.topics?.join(' / ') || '—' }}</td><td>{{ adminAges[story.ageBand] || '—' }}</td>
            <td>{{ story.pageCount ?? story.pages?.length ?? 0 }}</td>
            <td><span class="management-badge" :data-status="story.status">{{ adminStatuses[story.status] || story.status }}</span></td>
            <td>{{ story.licenseNote || '—' }}</td><td>{{ adminDate(story.createdAt) }}<br>{{ adminDate(story.reviewedAt) }}</td>
            <td><div class="admin-card-actions">
              <button class="secondary" type="button" @click="inspectBook(story)">查看页面</button>
              <button v-if="['DRAFT', 'PENDING_REVIEW'].includes(story.status) && !(story.isTeamOriginal && story.versionNumber > 1)" class="primary" type="button" :disabled="sectionLoading || admin.busy || story.canPublish === false"
                      @click="confirmAction = { label: '审核并发布', resource: story.title, run: () => setStoryStatusAction(story.storyVersionId, 'PUBLISHED') }">审核并发布</button>
              <button v-if="['PUBLISHED', 'RETIRED'].includes(story.status)" class="danger" type="button" :disabled="sectionLoading || admin.busy"
                      @click="confirmAction = { label: '撤回', resource: story.title, run: () => setStoryStatusAction(story.storyVersionId, 'WITHDRAWN') }">撤回</button>
            </div></td>
          </tr></tbody>
        </table>
      </div>
      <p v-if="!currentItems.length && !sectionLoading && !sectionError" class="management-panel">还没有匹配的馆藏版本。</p>
    </template>

    <template v-else>
      <section class="admin-toolbar">
        <div><strong>知识版本</strong><span>{{ currentItems.length }} 个版本</span></div>
        <details class="admin-create-panel">
          <summary class="primary">＋ 新建知识条目</summary>
          <form class="admin-form" @submit.prevent="createKnowledge">
            <label class="form-field"><span>稳定标识</span><input v-model="knowledgeForm.itemKey" placeholder="guided-observation"></label>
            <label class="form-field"><span>标题</span><input v-model="knowledgeForm.title"></label>
            <label class="form-field"><span>来源名称</span><input v-model="knowledgeForm.sourceTitle"></label>
            <label class="form-field"><span>来源定位</span><input v-model="knowledgeForm.sourceReference"></label>
            <label class="form-field"><span>章节/定位</span><input v-model="knowledgeForm.locator"></label>
            <label class="form-field"><span>年龄段</span><select v-model="knowledgeForm.ageBand"><option value="">全龄</option><option value="AGE_3_4">3～4 岁</option><option value="AGE_4_5">4～5 岁</option><option value="AGE_5_6">5～6 岁</option></select></label>
            <label class="form-field"><span>主题标签</span><input v-model="knowledgeForm.topicTags" placeholder="通用，亲子阅读"></label>
            <label class="form-field"><span>任务类型</span><input v-model="knowledgeForm.taskTypes" placeholder="GUIDANCE, SAFETY"></label>
            <label class="form-field"><span>初始状态</span><select v-model="knowledgeForm.status"><option value="DRAFT">草稿</option><option value="APPROVED">审核通过</option></select></label>
            <label class="form-field admin-wide"><span>知识正文</span><textarea v-model="knowledgeForm.content" rows="6"></textarea></label>
            <button class="primary" type="submit" :disabled="sectionLoading || admin.busy">{{ admin.busy ? '正在保存…' : '创建知识版本' }}</button>
          </form>
        </details>
      </section>

      <div v-if="currentItems.length" class="management-scroll" role="region" tabindex="0" aria-label="知识库版本">
        <table class="management-table">
          <thead><tr><th>知识条目</th><th>主题</th><th>适龄</th><th>任务</th><th>状态</th><th>审核时间</th><th>操作</th></tr></thead>
          <tbody><tr v-for="item in currentItems" :key="item.knowledgeItemId">
            <td><strong>{{ item.title }}</strong><br><small>{{ item.itemKey }} · v{{ item.versionNumber }}</small></td>
            <td>{{ item.topicTags?.join(' / ') || '—' }}</td><td>{{ adminAges[item.ageBand] || '全龄' }}</td><td>{{ item.taskTypes?.join(' / ') || '—' }}</td>
            <td><span class="management-badge" :data-status="item.status">{{ item.current ? '当前有效' : adminStatuses[item.status] }}</span></td>
            <td>{{ adminDate(item.reviewedAt) }}</td>
            <td><div class="admin-card-actions">
              <button class="secondary" type="button" @click="knowledgeDetail = item">查看详情</button>
              <button v-if="item.status === 'DRAFT'" class="primary" type="button" :disabled="sectionLoading || admin.busy"
                      @click="confirmAction = { label: '审核通过', resource: item.title, source: [item.sourceTitle, item.sourceReference, item.locator].filter(Boolean).join(' · '), run: () => updateKnowledgeAction(item.knowledgeItemId, { status: 'APPROVED' }) }">审核通过</button>
              <button v-if="item.status !== 'RETIRED'" class="secondary" type="button" :disabled="sectionLoading || admin.busy" @click="openRevision(item)">创建修订</button>
              <button v-if="item.status === 'APPROVED'" class="danger" type="button" :disabled="sectionLoading || admin.busy"
                      @click="confirmAction = { label: '停用', resource: item.title, run: () => updateKnowledgeAction(item.knowledgeItemId, { status: 'RETIRED' }) }">停用</button>
            </div></td>
          </tr></tbody>
        </table>
      </div>
      <p v-if="!currentItems.length && !sectionLoading && !sectionError" class="management-panel">还没有匹配的知识版本。</p>
    </template>

    <button v-if="section === 'knowledge' ? admin.nextKnowledgePage : admin.nextStoryPage" class="secondary" type="button" :disabled="sectionLoading || admin.busy" @click="emit('more', section)">加载更多</button>

    <div v-if="bookDetail && !confirmAction" class="modal-backdrop" @click.self="closeBook">
      <section v-modal-focus="closeBook" class="modal-card" role="dialog" aria-modal="true" aria-labelledby="management-book-title">
        <div class="modal-head"><h2 id="management-book-title">{{ bookDetail.title }}</h2>
          <button type="button" class="modal-close" aria-label="关闭" @click="closeBook">×</button></div>
        <YayaLoading v-if="detailLoading" label="正在读取绘本版本…" />
        <template v-else>
          <dl class="management-facts">
            <dt>版本与状态</dt><dd>v{{ bookDetail.versionNumber }} · {{ adminStatuses[bookDetail.status] }}</dd>
            <dt>适龄</dt><dd>{{ adminAges[bookDetail.ageBand] || '—' }}</dd>
            <dt>主题</dt><dd>{{ bookDetail.topics.join(' / ') }}</dd>
            <dt>许可依据</dt><dd>{{ bookDetail.licenseNote }}</dd>
            <template v-if="bookDetail.editionReview">
              <dt>升级审核</dt>
              <dd>{{ bookDetail.editionReview.qualityGrade || '待评级' }} · {{ editionStageLabel }}</dd>
              <dt v-if="bookDetail.editionReview.reviewNotes">审核记录</dt>
              <dd v-if="bookDetail.editionReview.reviewNotes">{{ bookDetail.editionReview.reviewNotes }}</dd>
            </template>
          </dl>
          <img v-if="bookDetail.coverRef" :src="mediaUrl(bookDetail.coverRef)" alt="绘本封面" width="120">
          <h3>内页（{{ bookDetail.pageCount }} 页）</h3>
          <ol class="admin-pages">
            <li v-for="page in bookDetail.pages" :key="page.pageNumber">
              <strong>第 {{ page.pageNumber }} 页</strong><p>{{ page.text }}</p>
              <img v-if="page.imageRef" :src="mediaUrl(page.imageRef)" loading="lazy" width="180" :alt="'第 ' + page.pageNumber + ' 页插画'"
                   @load="pagePreview(page.pageNumber, true)" @error="pagePreview(page.pageNumber, false)">
              <p v-else class="management-muted">暂无可预览的插画。</p>
              <p v-if="upgradeDraft && pagePreviews[page.pageNumber] === false" class="form-error">插画加载失败，请重新打开详情后核对。</p>
              <label v-if="upgradeDraft && !historyError" class="edition-page-review"><input v-model="checkedPages" type="checkbox" :value="page.pageNumber" :disabled="!pagePreviews[page.pageNumber]"> 已审阅第 {{ page.pageNumber }} 页正文与插画</label>
            </li>
          </ol>
          <h3 v-if="bookDetail.branches.length">分支结构</h3>
          <ul><li v-for="branch in bookDetail.branches" :key="branch.branchId">第 {{ branch.fromPageNumber }} 页 → 第 {{ branch.nextPageNumber }} 页 · {{ branch.choiceLabel }}（{{ branch.reviewStatus }}）</li></ul>
          <form v-if="bookDetail.isTeamOriginal && !historyError" class="admin-form edition-review" @submit.prevent="saveReview">
            <h3 class="admin-wide">版本质量审核</h3>
            <label class="form-field">质量等级<select v-model="reviewForm.qualityGrade" required><option value="" disabled>待评级</option><option v-for="grade in ['A','B','C']" :key="grade">{{ grade }}</option></select></label>
            <label class="form-field">制作阶段<select v-model="reviewForm.workStage"><option v-for="(label, stage) in editionStages" :key="stage" :value="stage">{{ label }}</option></select></label>
            <label class="form-field admin-wide">审核说明<textarea v-model.trim="reviewForm.reviewNotes" required maxlength="4000" rows="2"></textarea></label>
            <button type="submit" class="secondary" :disabled="reviewBusy || admin.busy">保存审核记录</button>
            <p v-if="reviewError" class="form-error" role="alert">{{ reviewError }}</p>
          </form>
          <h3>版本历史</h3>
          <p v-if="historyError" role="alert" class="form-error">版本历史加载失败。{{ historyError }}
            <button type="button" class="secondary" @click="inspectBook(bookDetail)">重试版本历史</button>
          </p>
          <ul v-else-if="bookDetail.isTeamOriginal" class="edition-history">
            <li v-for="version in history" :key="version.storyVersionId">
              <button type="button" class="secondary" :disabled="version.storyVersionId === bookDetail.storyVersionId || reviewBusy"
                      @click="inspectBook(version)">v{{ version.versionNumber }} · {{ version.status === 'PUBLISHED' ? '当前发布' : version.status === 'RETIRED' ? '已归档' : adminStatuses[version.status] }}（#{{ version.storyVersionId }}）</button>
              <p>{{ version.qualityGrade || '待评级' }} · {{ editionStages[version.workStage] }} · 前版 {{ version.previousVersionId ? '#' + version.previousVersionId : '无' }}</p>
              <p v-if="version.reviewNotes">{{ version.reviewNotes }}</p>
            </li>
          </ul>
          <ul v-else><li v-for="version in bookDetail.versions" :key="version.storyVersionId">
            <button class="secondary" type="button" :disabled="version.storyVersionId === bookDetail.storyVersionId"
                    @click="inspectBook({ ...bookDetail, storyVersionId: version.storyVersionId })">v{{ version.versionNumber }} · {{ adminStatuses[version.status] }}</button>
          </li></ul>
          <p v-if="!historyError && rollbackHint" class="management-muted">{{ rollbackHint }}</p>
          <button v-if="bookDetail.isTeamOriginal && !historyError && bookDetail.status === 'RETIRED'" type="button" class="primary"
                  :disabled="admin.busy || reviewBusy || !!rollbackHint" @click="confirmEditionChange(true)">{{ currentEdition ? '回切到此版本' : '恢复上架此版本' }}</button>
          <p v-if="publishHint" class="management-muted">{{ publishHint }}</p>
          <button v-if="upgradeDraft && !historyError" type="button" class="primary" :disabled="admin.busy || reviewBusy || !!publishHint"
                  @click="confirmEditionChange(false)">审核并发布新版</button>
          <button v-if="!bookDetail.isTeamOriginal || (!historyError && bookDetail.status === 'PUBLISHED')" type="button" class="primary" :disabled="admin.busy || reviewBusy" @click="newEdition">以此版本创建草稿</button>
          <button v-if="bookDetail.isTeamOriginal && !historyError && !currentEdition && bookDetail.status === 'WITHDRAWN' && bookDetail.reviewedAt != null"
                  type="button" class="primary" :disabled="admin.busy || reviewBusy" @click="newEdition">创建恢复草稿</button>
        </template>
      </section>
    </div>

    <div v-if="knowledgeDetail" class="modal-backdrop" @click.self="knowledgeDetail = null">
      <section v-modal-focus="() => knowledgeDetail = null" class="modal-card" role="dialog" aria-modal="true" aria-labelledby="management-knowledge-title">
        <div class="modal-head"><h2 id="management-knowledge-title">{{ knowledgeDetail.title }}</h2>
          <button type="button" class="modal-close" aria-label="关闭" @click="knowledgeDetail = null">×</button></div>
        <p>{{ knowledgeDetail.itemKey }} · v{{ knowledgeDetail.versionNumber }}</p>
        <p>{{ [knowledgeDetail.sourceTitle, knowledgeDetail.sourceReference, knowledgeDetail.locator].filter(Boolean).join(' · ') }}</p>
        <p>{{ knowledgeDetail.content }}</p>
        <button class="secondary" type="button" @click="Object.assign(filters, { query: '', topic: '', ageBand: '', status: '', task: '', itemKey: knowledgeDetail.itemKey }); knowledgeDetail = null; applyFilters()">查看版本历史</button>
      </section>
    </div>

    <div v-if="confirmAction" class="modal-backdrop" @click.self="!admin.busy && (confirmAction = null)">
      <section v-modal-focus="() => { if (!admin.busy) confirmAction = null }" class="modal-card" role="dialog" aria-modal="true" aria-labelledby="management-action-title">
        <h2 id="management-action-title">确认{{ confirmAction.label }}？</h2>
        <p>{{ confirmAction.resource }}</p>
        <p v-if="confirmAction.source">{{ confirmAction.source }}</p>
        <p v-if="sectionError" class="form-error" role="alert">{{ sectionError }}</p>
        <div class="modal-actions">
          <button class="secondary" type="button" :disabled="admin.busy" data-modal-initial-focus @click="confirmAction = null">取消</button>
          <button class="primary" type="button" :disabled="admin.busy" @click="confirmChange">{{ admin.busy ? '正在处理…' : '确认操作' }}</button>
        </div>
      </section>
    </div>

    <div v-if="revising" class="modal-backdrop" @click.self="revising = null">
      <section v-modal-focus="() => { if (!admin.busy) revising = null }" class="modal-card" role="dialog" aria-modal="true" aria-labelledby="knowledge-revision-title">
        <div class="modal-head">
          <div><h2 id="knowledge-revision-title">创建知识修订</h2><p>{{ revising.itemKey }} · 将生成新版本并保留历史引用</p></div>
          <button class="modal-close" type="button" aria-label="关闭" @click="revising = null">×</button>
        </div>
        <label class="form-field"><span>修订正文</span><textarea v-model="revisionForm.content" rows="7"></textarea></label>
        <label class="form-field"><span>新版本状态</span><select v-model="revisionForm.status"><option value="DRAFT">草稿</option><option value="APPROVED">审核通过</option></select></label>
        <div class="modal-actions">
          <button class="secondary" type="button" :disabled="sectionLoading || admin.busy" @click="revising = null">取消</button>
          <button class="primary" type="button" :disabled="sectionLoading || admin.busy || !revisionForm.content.trim()" @click="saveRevision">{{ admin.busy ? '正在保存…' : '保存新版本' }}</button>
        </div>
      </section>
    </div>
  </section>
</template>
