<script setup>
import { computed } from 'vue'
import AccountIcon from './AccountIcon.vue'
import { countReadPages } from '../data/readingProgress'

const props = defineProps({
  book: Object,
  session: Object,
  title: { type: String, required: true },
  statusLabel: String,
  action: String,
  favorite: Boolean,
  canFavorite: Boolean,
})
defineEmits(['open', 'favorite'])

const percent = computed(() => {
  const total = props.book?.pageCount
  if (!props.session || !total || props.book.branches?.length || props.session.carriedPrefixPageCount) return null
  return Math.min(100, Math.round(countReadPages(props.session) / total * 100))
})
</script>

<template>
  <article class="account-reading-card">
    <img class="account-book-cover" :src="book?.cover || '/assets/image-placeholder.svg'" alt="" loading="lazy" decoding="async" width="120" height="160">
    <div class="account-book-identity">
      <h3>{{ title }}</h3>
      <span v-if="book?.ageLabel && book.ageLabel !== '适龄信息暂缺'" class="family-chip">{{ book.ageLabel }}</span>
    </div>
    <div v-if="session" class="account-book-progress">
      <p><AccountIcon name="book" />第 {{ session.currentPage || '—' }} 页 · {{ statusLabel }}</p>
      <div v-if="percent !== null" class="family-meter-label">
        <progress :value="percent" max="100" :aria-label="`${title}阅读进度`" /><span>{{ percent }}%</span>
      </div>
      <small v-else>已浏览 {{ countReadPages(session) }} 页</small>
    </div>
    <div v-else-if="book?.summary && book.summary !== '内容简介暂缺'" class="account-book-progress">
      <p class="account-book-summary">{{ book.summary }}</p>
    </div>
    <button v-if="action" class="secondary account-book-action" type="button" @click="$emit('open')">
      <AccountIcon :name="action === '继续阅读' ? 'play' : 'chevron'" />{{ action }}
    </button>
    <button v-if="book && canFavorite" class="favorite-button" type="button" :aria-pressed="favorite"
            :aria-label="`收藏《${title}》`" @click="$emit('favorite', book)">
      <AccountIcon name="heart" />
    </button>
  </article>
</template>
