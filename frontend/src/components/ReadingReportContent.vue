<script setup>
import YayaLoading from './YayaLoading.vue'
import { computed, ref } from 'vue'
import OnboardingSummary from './onboarding/OnboardingSummary.vue'
import AccountIcon from './AccountIcon.vue'
import { countReadPages } from '../data/readingProgress'
import { formatBookAge } from '../data/bookMetadata'
import { historyTime } from '../data/readingHistory'

const props = defineProps({ book: { type: Object, required: true }, session: { type: Object, required: true }, report: Object })
const reportStart = ref(null)
const details = computed(() => props.report?.details)
const facts = computed(() => details.value?.facts)
const title = computed(() => props.book.title)
const pageCount = computed(() => props.book.pageCount ?? props.book.pages?.length)
const duration = computed(() => facts.value?.durationSeconds == null ? '' :
  facts.value.durationSeconds < 60 ? '不到 1 分钟' : `约 ${Math.round(facts.value.durationSeconds / 60)} 分钟`)
const activities = computed(() => {
  if (props.report?.status !== 'READY' || !Array.isArray(props.report.activities)) return []
  return props.report.activities.filter(item =>
    typeof item === 'string' ? item.trim() : item?.name && Array.isArray(item.materials) && Array.isArray(item.steps))
})
const fullReport = computed(() => props.report?.status === 'READY' && details.value?.source === 'AI')
</script>

<template>
  <OnboardingSummary :session="session" :report="report" :target="reportStart" />
  <div class="reading-report-layout">
    <aside class="reading-report-sidebar">
      <section class="reading-report-card reading-report-book" aria-label="本次绘本">
        <img v-if="book.cover" :src="book.cover" :alt="`${title}封面`">
        <div>
          <h3>{{ title }}</h3>
          <p v-if="book.author">{{ book.author }}</p>
          <small>{{ book.ageLabel || formatBookAge(book) }} <template v-if="pageCount">· {{ pageCount }} 页</template></small>
        </div>
      </section>
      <section class="reading-report-card">
        <h3><AccountIcon name="star" />本次共读概况</h3>
        <dl class="reading-report-metrics">
          <div><dt>访问页面</dt><dd>{{ facts?.visitedPages ?? countReadPages(session) }}</dd></div>
          <div><dt>有效互动</dt><dd>{{ facts?.interactions ?? '—' }}</dd></div>
          <div><dt>芽芽提问</dt><dd>{{ facts?.yayaQuestions ?? '—' }}</dd></div>
        </dl>
        <p v-if="duration"><AccountIcon name="clock" /> 共读时长 · {{ duration }}</p>
        <p v-if="facts?.startedAt"><AccountIcon name="calendar" /> 阅读时间 · <time :datetime="facts.startedAt">{{ historyTime(facts.startedAt) }}</time></p>
      </section>
    </aside>
    <section class="reading-report-content summary-report" aria-label="本次共读小结内容">
      <article ref="reportStart" class="reading-report-card reading-report-story" tabindex="-1">
        <h3><AccountIcon name="book" />今天的共读故事</h3>
        <p v-if="!report" role="status">小结暂未加载，可以刷新查看。</p>
        <YayaLoading v-else-if="report.status === 'PENDING'" class="report-state" label="小结正在生成。芽芽正在整理这次共读的小故事……" />
        <p v-else-if="report.status === 'FAILED'" class="report-state" role="status">小结生成失败，已保留本次阅读记录。</p>
        <p v-else-if="details?.source === 'FACTS'" class="report-state" role="status">已整理本次阅读记录。</p>
        <p v-else-if="report.status === 'READY'" class="report-state" role="status">小结已生成。</p>
        <p v-if="details?.storyRecap || report?.summary">{{ details?.storyRecap || report.summary }}</p>
      </article>
      <article v-if="fullReport || details?.readingMoments?.length" class="reading-report-card">
          <h3><AccountIcon name="star" />共读中的一个瞬间</h3>
          <template v-for="moment in details.readingMoments" :key="moment.evidenceEventId">
            <blockquote v-if="moment.quote">“{{ moment.quote }}”</blockquote>
            <p>{{ moment.description }}</p>
          </template>
          <p v-if="!details.readingMoments?.length" class="report-state">这次没有记录可引用的互动。</p>
      </article>
      <template v-if="fullReport">
        <article class="reading-report-card">
          <h3><AccountIcon name="sprout" />芽芽注意到的小细节</h3>
          <ul v-if="details.observations?.length">
            <li v-for="item in details.observations" :key="item.evidenceEventId">{{ item.description }}</li>
          </ul>
          <p v-else class="report-state">这次没有其他互动细节可展示。</p>
        </article>
        <article v-if="details.nextConversation" class="reading-report-card">
          <h3><AccountIcon name="chat" />下次可以这样聊</h3>
          <p>{{ details.nextConversation.question }}</p>
          <small>回看第 {{ details.nextConversation.relatedPageNumbers.join('、') }} 页</small>
        </article>
        <article v-if="details.familyActivity" class="reading-report-card report-activity">
          <h3><AccountIcon name="spark" />亲子延伸活动</h3>
          <h4>{{ details.familyActivity.title }}</h4>
          <p>{{ details.familyActivity.description }}</p>
          <p>准备材料：{{ details.familyActivity.materials.join('、') }}</p>
          <ol><li v-for="step in details.familyActivity.steps" :key="step">{{ step }}</li></ol>
        </article>
      </template>
      <template v-else>
        <template v-for="(activity, index) in activities" :key="index">
          <p v-if="typeof activity === 'string'" class="reading-report-card">{{ activity }}</p>
          <article v-else class="reading-report-card report-activity">
            <h3>亲子活动 · {{ activity.name }}</h3>
            <p v-if="activity.materials.length">准备材料：{{ activity.materials.join('、') }}</p>
            <ol v-if="activity.steps.length"><li v-for="(step, i) in activity.steps" :key="i">{{ step }}</li></ol>
          </article>
        </template>
      </template>
      <slot />
    </section>
  </div>
</template>

<style scoped>
.reading-report-layout { display: grid; grid-template-columns: minmax(210px, .9fr) minmax(0, 2fr); gap: 15px; text-align: left; color: #274135; }
.reading-report-sidebar, .reading-report-content { display: grid; gap: 12px; align-content: start; min-width: 0; }
.reading-report-content { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.reading-report-card { padding: clamp(13px, 1.5vw, 20px); border-radius: 16px; background: #fffcf5; border: 1px solid #ede1ca; min-width: 0; }
.reading-report-story, .reading-report-content :slotted(*) { grid-column: 1 / -1; }
.reading-report-card h3 { display: flex; gap: 6px; align-items: center; margin: 0 0 9px; font-size: clamp(1rem, 1.4vw, 1.2rem); line-height: 1.35; }
.reading-report-card svg { flex: 0 0 20px; width: 20px; height: 20px; color: #688448; vertical-align: middle; }
.reading-report-card p, .reading-report-card li, .reading-report-card small { margin: 0 0 5px; line-height: 1.65; overflow-wrap: anywhere; }
.reading-report-card h4 { margin: 0 0 5px; }
.reading-report-story > p { font-size: 1.05rem; line-height: 1.75; }
.reading-report-card .report-state { color: #5c695e; font-size: .84rem; }
.reading-report-book { display: flex; gap: 13px; align-items: center; }
.reading-report-book img { width: clamp(65px, 7vw, 104px); aspect-ratio: 3 / 4; object-fit: cover; border-radius: 8px; }
.reading-report-metrics { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; padding: 0 0 10px; border-bottom: 1px solid #eee4d2; }
.reading-report-metrics div { display: flex; flex-direction: column-reverse; gap: 3px; text-align: center; }
.reading-report-metrics dt { font-size: .8rem; }
.reading-report-metrics dd { margin: 0; color: #35573d; font: 700 1.5rem var(--font-story, serif); }
.reading-report-card blockquote { margin: 0 0 8px; padding: 9px; border-radius: 8px; color: #634523; background: #fff1c9; }
.reading-report-card ol, .reading-report-card ul { margin: 5px 0 0; padding-inline-start: 1.4em; }
@media (max-width: 720px) {
  .reading-report-layout, .reading-report-content { grid-template-columns: minmax(0, 1fr); }
}
</style>
