<script setup>
import YayaLoading from '../components/YayaLoading.vue'
import { useOnboarding } from '../composables/useOnboarding'
import { computed, ref, watch } from 'vue'
import BookCarousel from '../components/BookCarousel.vue'
import YayaGuideBubble from '../components/onboarding/YayaGuideBubble.vue'
import EmptyState from '../components/EmptyState.vue'
import { bookStatusLabel } from '../data/preview'

const props = defineProps({
  books: { type: Array, default: () => [] },
  selectedId: { type: String, default: '' },
  filters: { type: Object, default: () => ({ ageBand: '', topic: '' }) },
  loading: { type: Boolean, default: false },
  starting: { type: Boolean, default: false },
  nextPage: { type: Number, default: null },
  source: { type: String, default: 'preview' },
  error: { type: String, default: '' },
  auth: { type: Object, default: () => ({}) },
  activeProfile: { type: Object, default: null },
  recommendations: { type: Array, default: () => [] },
  recommendationsLoading: { type: Boolean, default: false },
  recommendationsError: { type: String, default: '' },
})

const onboarding = useOnboarding()
const emit = defineEmits(['select', 'detail', 'start', 'filter', 'login', 'more', 'recommend', 'workshop'])
const category = ref(props.filters.ageBand ? 'age' : props.filters.topic ? 'topic' : '')

const ageOptions = [
  ['AGE_3_4', '3–4 岁'],
  ['AGE_4_5', '4–5 岁'],
  ['AGE_5_6', '5–6 岁'],
]
const topicOptions = ['亲子依恋', '安全感', '想象力', '友谊', '自然观察', '勇气', '生命成长'].map((topic) => [topic, topic])
const options = computed(() => category.value === 'age' ? ageOptions : category.value === 'topic' ? topicOptions : [])
const currentOption = computed(() => category.value === 'age' ? props.filters.ageBand : props.filters.topic)
const activeFilters = computed(() => [
  props.filters.ageBand && (ageOptions.find(([value]) => value === props.filters.ageBand)?.[1] || props.filters.ageBand),
  props.filters.topic,
].filter(Boolean).join(' · '))
const selected = computed(() => props.selectedId ? props.books.find((book) => book.id === props.selectedId) : props.books[0])
const pendingChoice = ref(null)
const guideStep = computed(() => {
  if (!onboarding?.choosing.value || onboarding.overlay.value === 'guide' || selected.value?.source !== 'api' || props.loading) return null
  const step = onboarding.bookHint.value
  return step === 'cover' && props.books.length < 2 ? 'detail' : step
})
watch(() => selected.value?.id, id => {
  if (id && id === pendingChoice.value && guideStep.value === 'cover') onboarding.markBookHint('detail')
  pendingChoice.value = null
})

function selectCover(id) {
  if (guideStep.value === 'cover') pendingChoice.value = id
  emit('select', id)
}

function showDetail(book) {
  if (guideStep.value) onboarding.markBookHint('start')
  emit('detail', book)
}
const selectedRecommendation = computed(() => (
  props.recommendations.find((item) => item.storyVersionId === selected.value?.storyVersionId) || null
))

function applyFilters(ageBand, topic) {
  emit('filter', { ageBand, topic })
  emit('recommend', topic)
}

function toggleCategory(value) {
  category.value = category.value === value ? '' : value
  if (!category.value) applyFilters('', '')
}

function resetFilters() {
  category.value = ''
  applyFilters('', '')
}

function chooseFilter(value) {
  if (category.value === 'age') applyFilters(value, '')
  if (category.value === 'topic') applyFilters('', value)
}
</script>

<template>
  <main class="page page-width library-page">
    <div class="library-content">
      <div class="library-top-row">
        <aside class="library-filter-panel" :class="{ expanded: category }" aria-labelledby="library-title">
          <h2 id="library-title">绘本馆</h2>
          <p>展示公开绘本和当前账号已审核的私有绘本</p>
          <div v-if="auth.authenticated && auth.role === 'GUARDIAN' && activeProfile" class="library-recommendation-intro">
            <span>✦ 为{{ activeProfile.nickname || '孩子' }}推荐</span>
            <strong>根据年龄、兴趣和阅读时长挑选</strong>
            <small v-if="recommendationsLoading">正在更新推荐条件…</small>
          </div>
          <p v-if="recommendationsError" class="form-error" role="alert">{{ recommendationsError }}</p>
          <div class="library-category-rows">
            <div class="library-category-row">
              <button class="library-category-chip" :class="{ active: !activeFilters && !category }" type="button" :aria-pressed="!activeFilters" @click="resetFilters">全部</button>
              <button class="library-category-chip" :class="{ active: category === 'age' }" type="button" :aria-expanded="category === 'age'" @click="toggleCategory('age')">年龄</button>
              <button class="library-category-chip" :class="{ active: category === 'topic' }" type="button" :aria-expanded="category === 'topic'" @click="toggleCategory('topic')">主题</button>
              <button class="library-category-chip" type="button" disabled>阅读时长</button>
            </div>
          </div>
          <p v-if="activeFilters">当前筛选：{{ activeFilters }}</p>
          <div v-if="options.length" class="library-filter-expand">
            <strong>{{ category === 'age' ? '年龄' : '主题' }}：选择具体条件</strong>
            <div class="library-option-list">
              <button class="library-option-chip" :class="{ active: !activeFilters }" type="button" :aria-pressed="!activeFilters" @click="chooseFilter('')">全部</button>
              <button v-for="[value, label] in options" :key="value" class="library-option-chip" :class="{ active: currentOption === value }" type="button" :aria-pressed="currentOption === value" @click="chooseFilter(value)">{{ label }}</button>
            </div>
          </div>
          <section class="library-workshop-entry" aria-labelledby="library-workshop-title">
            <strong id="library-workshop-title">没找到想要的？<span>试试自己生成。</span></strong>
            <button class="secondary library-workshop-button" type="button" @click="emit('workshop')">
              去创作工坊 →
            </button>
          </section>
        </aside>

        <YayaLoading v-if="loading && (nextPage === null || !selected)" mode="book" label="正在加载绘本" />
        <article v-else-if="selected" class="library-feature-card">
          <div class="library-feature-cover"><img :src="selected.cover" :alt="`${selected.title}封面`" fetchpriority="high" decoding="async" width="240" height="320"></div>
          <div class="library-feature-copy">
            <span class="pill">{{ bookStatusLabel(selected.status) }} · 亲子共读</span>
            <h2>{{ selected.title }}</h2>
            <p>{{ selected.author }} · {{ selected.ageLabel }} · {{ selected.pageCount }} 页</p>
            <div class="reason-box">
              <strong>{{ selectedRecommendation ? '推荐理由：' : '内容简介：' }}</strong>
              {{ selectedRecommendation?.reason || selected.summary }}
            </div>
            <div class="feature-actions">
              <button class="primary" type="button" data-guide="library-book-detail" @click="showDetail(selected)">查看详情</button>
              <button class="secondary" type="button" data-guide="library-start-reading" :disabled="starting" @click="emit('start', selected)">{{ starting ? '正在创建阅读会话…' : '开始阅读' }}</button>
            </div>
            <YayaGuideBubble v-if="guideStep === 'detail'" title="看看这本绘本" anchor="[data-guide='library-book-detail']"
              action="下一步" dismiss="暂时看看" @action="onboarding.markBookHint('start')" @dismiss="onboarding.pause">
              这里能看到绘本介绍、适合年龄和故事内容。
            </YayaGuideBubble>
            <YayaGuideBubble v-if="guideStep === 'start' && !starting" title="芽芽陪你一起读" anchor="[data-guide='library-start-reading']"
              dismiss="暂时看看" @dismiss="onboarding.pause">准备好了就点「开始阅读」，和宝贝一起读这个故事。</YayaGuideBubble>
          </div>
        </article>
        <div v-else-if="error && books.length" class="empty-state">所选绘本尚未加载，可以重试或选择其他绘本。</div>
        <EmptyState v-else title="没有找到符合条件的可见绘本" description="当前账号可读取的绘本为空，可切换条件或等待内容发布。">
          <button class="primary" type="button" @click="resetFilters">查看全部</button>
        </EmptyState>
      </div>
      <YayaGuideBubble v-if="guideStep === 'cover' && !starting" class="library-cover-guide" title="来选一本喜欢的绘本" anchor="[data-guide='library-book-cover'][aria-label^='选择']"
        dismiss="暂时看看" @dismiss="onboarding.pause">点下方的封面选书，再看看故事详情。</YayaGuideBubble>
      <BookCarousel v-if="books.length" :books="books" :selected-id="selected?.id" :starting="starting" @select="selectCover" @start="emit('start', $event)" />
      <div v-if="nextPage !== null">
        <p v-if="error" role="alert">{{ error }}</p>
        <button class="secondary" type="button" :disabled="loading" @click="emit('more')">
          <template v-if="loading">正在加载…</template>
          <template v-else>{{ nextPage === 1 ? '重新加载书架' : '加载更多绘本' }}</template>
        </button>
      </div>
    </div>
  </main>
</template>

<style scoped>
.library-cover-guide { margin-inline-start: auto; margin-inline-end: clamp(0px, 12vw, 180px); }
@media (max-width: 900px) { .library-cover-guide { margin-inline-end: 0; } }
</style>
