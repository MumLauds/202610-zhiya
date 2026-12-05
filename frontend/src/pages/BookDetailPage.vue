<script setup>
import YayaLoading from '../components/YayaLoading.vue'
import { bookStatusLabel } from '../data/preview'
import { useOnboarding } from '../composables/useOnboarding'
import YayaGuideBubble from '../components/onboarding/YayaGuideBubble.vue'
const onboarding = useOnboarding()
defineProps({
  book: { type: Object, default: null },
  loading: { type: Boolean, default: false },
  retryIdentity: { type: Boolean, default: false },
  checkingIdentity: { type: Boolean, default: false },
})

const emit = defineEmits(['back', 'start', 'setup-child', 'retry-identity'])
</script>

<template>
  <main class="detail-page page-width">
    <div class="detail-toolbar">
      <button class="secondary" type="button" @click="emit('back')">← 返回绘本馆</button>
      <span class="detail-breadcrumb">{{ book?.topics?.slice(0, 2).join(' / ') || '绘本详情' }}</span>
    </div>
    <YayaLoading v-if="loading" class="reader-loading" mode="overlay" label="正在准备绘本……" />
    <article v-else-if="book" class="detail-card">
      <div class="detail-cover-wrap">
        <div class="detail-cover"><img :src="book.cover" :alt="`${book.title}封面`"></div>
      </div>
      <div class="detail-copy">
        <span class="pill">{{ bookStatusLabel(book.status) }} · 亲子共读</span>
        <h1>{{ book.title }}</h1>
        <p class="detail-author">作者：{{ book.author }}</p>
        <div class="book-meta">
          <span>{{ book.ageLabel }}</span>
          <span>{{ book.pageCount }} 页</span>
          <span v-for="topic in book.topics" :key="topic">{{ topic }}</span>
        </div>
        <p class="detail-summary">{{ book.summary }}</p>
        <blockquote v-if="book.quote" class="detail-quote">{{ book.quote }}</blockquote>
        <div class="detail-actions">
          <button class="primary" type="button" data-guide="library-start-reading" :disabled="retryIdentity && checkingIdentity" @click="retryIdentity ? emit('retry-identity') : emit('start', book)">
            {{ retryIdentity ? (checkingIdentity ? '正在核验身份…' : '重试身份核验') : '开始阅读' }}
          </button>
          <button v-if="book.source === 'api' && !retryIdentity" class="secondary" type="button" @click="emit('setup-child', book)">设置儿童模式</button>
          <button class="secondary" type="button" @click="emit('back')">继续选书</button>
        </div>
        <YayaGuideBubble v-if="onboarding?.choosing.value && onboarding.overlay.value !== 'guide' && book.source === 'api' && !retryIdentity"
          title="芽芽陪你一起读" anchor="[data-guide='library-start-reading']" dismiss="暂时看看" @dismiss="onboarding.pause">
          点「开始阅读」，就能和宝贝一起读故事啦。
        </YayaGuideBubble>
      </div>
    </article>
    <div v-else-if="retryIdentity" class="empty-state">
      <div>
        <h2>暂时无法核验家长身份</h2>
        <p>重新核验后可继续查看这本绘本。</p>
        <button class="primary" type="button" :disabled="checkingIdentity" @click="emit('retry-identity')">
          {{ checkingIdentity ? '正在核验身份…' : '重试身份核验' }}
        </button>
      </div>
    </div>
    <div v-else class="empty-state"><div><h2>绘本暂不可用</h2><p>可能尚未发布，或当前账号没有访问权限。</p></div></div>
  </main>
</template>
