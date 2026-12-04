<script setup>
import AccountIcon from './AccountIcon.vue'
import { mediaUrl } from '../api/client'
import { historyStatusIcons, historyStatusLabels, historyTime } from '../data/readingHistory'

defineProps({
  sessions: { type: Array, required: true },
  grouped: Boolean,
  oldestFirst: Boolean,
  deleting: Boolean,
})
const emit = defineEmits(['sort', 'open', 'delete'])
</script>

<template>
  <table class="family-history-table growth-table" aria-label="阅读会话" role="table">
    <thead role="rowgroup"><tr role="row">
      <th scope="col" :aria-sort="oldestFirst ? 'ascending' : 'descending'">
        <span v-if="grouped">阅读时间</span>
        <button v-else class="family-sort-time" type="button" @click="emit('sort')">
          阅读时间 <AccountIcon name="arrowDown" :class="{ 'is-ascending': oldestFirst }" />
        </button>
      </th>
      <th scope="col">{{ grouped ? '绘本版本' : '绘本信息' }}</th>
      <th scope="col">会话编号</th><th scope="col">阅读页数</th><th scope="col">会话状态</th><th scope="col">操作</th>
    </tr></thead>
    <tbody role="rowgroup"><tr v-for="s in sessions" :key="s.readingSessionId" role="row">
      <td class="growth-time" role="cell"><time :datetime="s.lastReadAt">{{ historyTime(s.lastReadAt) }}</time></td>
      <td class="growth-book" role="cell">
        <span v-if="grouped">{{ s.title }} · 第 {{ s.versionNumber }} 版</span>
        <div v-else class="family-history-book">
          <img :src="s.coverRef ? mediaUrl(s.coverRef, 'thumbnail') : '/assets/image-placeholder.svg'" alt="" loading="lazy">
          <strong>{{ s.title }}</strong>
        </div>
      </td>
      <td role="cell">#{{ s.readingSessionId }}</td>
      <td role="cell">{{ s.pageCount }} 页</td>
      <td role="cell"><span class="family-chip" :data-reading-status="s.status">
        <AccountIcon :name="historyStatusIcons[s.status] || 'info'" />{{ historyStatusLabels[s.status] || '状态待确认' }}
      </span></td>
      <td class="growth-actions" role="cell">
        <div class="family-history-actions">
          <button v-if="s.status === 'FINISHED'" class="secondary" type="button" @click="emit('open', s)">查看小结</button>
          <button v-else-if="s.mode === 'PARENT_CHILD' && ['CREATED', 'IN_PROGRESS'].includes(s.status)"
            class="secondary" type="button" @click="emit('open', s)">继续阅读</button>
          <button class="danger" type="button" :aria-label="`删除记录 #${s.readingSessionId}`"
            :disabled="deleting" @click="emit('delete', s)">删除记录</button>
        </div>
      </td>
    </tr></tbody>
  </table>
</template>

<style scoped>
.growth-table { table-layout: fixed; min-width: 0; }
.growth-table th:last-child { width: 184px; }
.growth-table th:first-child { width: 145px; }
.growth-table td { overflow-wrap: anywhere; }
.growth-table .family-history-book img { width: 53px; height: 37px; object-fit: cover; }
.growth-table .family-history-actions { flex-wrap: wrap; }
@media (max-width: 900px) {
  .growth-table, .growth-table tbody { display: block; width: 100%; }
  .growth-table thead { display: none; }
  .growth-table tr { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: .3rem .65rem;
    margin: .5rem 0; padding: .65rem; border: 1px solid #e6ded0; border-radius: .7rem; }
  .growth-table td { padding: 0; border: 0; min-width: 0; }
  .growth-book { grid-column: 1 / -1; order: -1; }
  .growth-actions { grid-column: 1 / -1; margin-top: .2rem; }
  .growth-table .family-history-actions { justify-content: flex-start; }
}
</style>
