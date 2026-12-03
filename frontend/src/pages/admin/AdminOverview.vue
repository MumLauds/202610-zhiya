<script setup>
import YayaLoading from '../../components/YayaLoading.vue'
import { computed, ref } from 'vue'
import AccountIcon from '../../components/AccountIcon.vue'
import { adminDate, adminStatuses } from '../../data/adminSections'
import { useAdminResource } from './useAdminResource'

const days = ref('7')
const { data, loading, error, reload } = useAdminResource(() => 'overview', computed(() => ({ days: days.value })))
const metrics = [
  ['guardians', '家长账号', 'users'], ['profiles', '儿童档案', 'user'], ['libraryBooks', '馆藏绘本', 'book'],
  ['originalBooks', '原创绘本', 'edit'], ['pendingReview', '待审核馆藏版本', 'clock'],
  ['readingSessions', '阅读会话', 'bars'],
]
const maxSessions = computed(() => Math.max(1, ...(data.value?.readingTrend || []).map(day => day.sessions)))
</script>

<template>
  <section class="management-overview">
    <div class="management-section-head">
      <div><h1>运营概览</h1><p>系统运行、内容运营与 AI 服务的整体情况</p></div>
      <label class="management-period">阅读趋势
        <select v-model="days" aria-label="阅读趋势时间范围"><option value="7">最近 7 天</option><option value="30">最近 30 天</option></select>
      </label>
    </div>
    <div class="management-hero">
      <strong>知芽，让每个孩子<br>都爱上阅读与表达</strong>
      <img src="/assets/account-yaya.webp" alt="" width="160" height="183">
    </div>
    <YayaLoading v-if="loading" class="management-panel" label="正在读取运营数据…" />
    <div v-else-if="error" class="management-panel" role="alert">{{ error }} <button class="secondary" type="button" @click="reload">重试</button></div>
    <template v-else-if="data">
      <div class="management-metrics">
        <article v-for="[key, title, icon] in metrics" :key="key">
          <AccountIcon :name="icon" /><h2>{{ title }}</h2><strong>{{ data.counts[key].toLocaleString('zh-CN') }}</strong>
        </article>
      </div>
      <div class="management-overview-grid">
        <section class="management-panel">
          <h2>AI 服务配置</h2>
          <ul class="management-service-list">
            <li v-for="service in data.services" :key="service.name">
              <span>{{ service.name }}</span>
              <span class="management-badge" :data-status="service.configured ? 'AVAILABLE' : 'NOT_CHECKED'">
                {{ service.configured ? '已配置' : '配置缺失' }}
              </span>
            </li>
          </ul>
          <p class="management-muted">供应商可用性尚未检测。</p>
        </section>
        <section class="management-panel">
          <h2>阅读会话趋势</h2>
          <p class="management-muted">按 UTC 日期统计创建的会话。</p>
          <ol class="management-trend" :class="{ 'management-trend--compact': days === '30' }">
            <li v-for="{ day, sessions } in data.readingTrend" :key="day" :title="day + ' · ' + sessions + ' 次'">
              <span class="sr-only">{{ day }}，{{ sessions }} 次</span>
              <i aria-hidden="true" :style="{ height: sessions / maxSessions * 100 + '%' }" />
              <small aria-hidden="true">{{ day.slice(5) }}</small>
            </li>
          </ol>
        </section>
      </div>
      <section class="management-panel">
        <h2>最近管理活动</h2>
        <ul v-if="data.recentActivity?.length" class="management-service-list">
          <li v-for="event in data.recentActivity" :key="event.id">
            <span>管理员 #{{ event.adminId }} · {{ event.action }} · #{{ event.resourceId }}</span><time>{{ adminDate(event.occurredAt) }}</time>
          </li>
        </ul>
        <p v-else>{{ data.recentActivity === null ? adminStatuses.NOT_CONNECTED : '暂无已记录的管理操作。' }}</p>
      </section>
    </template>
  </section>
</template>
