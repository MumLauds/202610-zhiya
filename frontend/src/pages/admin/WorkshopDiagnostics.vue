<script setup>
import { computed, reactive, ref } from 'vue'
import { useAdminResource } from './useAdminResource'

const filters = [
  ['requestId', '请求 ID'], ['jobId', '任务 ID'],
  ['storybookId', '绘本 ID'], ['storyVersionId', '版本 ID'],
]
const textFields = [
  ['model_name', '文本模型'], ['finish_reason', '结束原因'], ['provider_request_id', '供应商请求 ID'],
  ['provider_http_status', 'HTTP 状态'], ['effective_max_tokens', '输出 Token 上限'],
  ['prompt_tokens', '输入 Token'], ['completion_tokens', '输出 Token'],
  ['duration_ms', '耗时（毫秒）'], ['json_parse_valid', 'JSON 校验'], ['story_structure_valid', '故事结构校验'],
  ['content_safety_passed', '内容安全校验'], ['reason', '文字失败原因'], ['illustration_issue', '插画元数据问题'],
]
const imageFields = [
  ['model', '图片模型'], ['providerRequestId', '供应商请求 ID'], ['httpStatus', 'HTTP 状态'],
  ['generationMs', '生成耗时（毫秒）'], ['downloadHttpStatus', '下载 HTTP 状态'],
  ['downloadMs', '下载耗时（毫秒）'], ['downloadBytes', '图片大小（字节）'],
  ['decoded', '解码'], ['stored', '存储'], ['providerImageCount', '供应商报告张数'],
]
const draft = reactive({})
const applied = ref({})
const page = ref(1)
const params = computed(() => ({ ...applied.value, page: page.value }))
const { data, loading, error, reload } = useAdminResource(() => 'workshop-diagnostics', params)

function search() {
  page.value = 1
  applied.value = Object.fromEntries(filters.map(([key]) => [key, draft[key]?.trim()]))
}

function format(value) {
  if (value === true) return '通过'
  if (value === false) return '未通过'
  return value ?? '暂未接入'
}
</script>

<template>
  <section class="management-panel">
    <h2>创作工坊生成诊断</h2>
    <form class="management-filters" @submit.prevent="search">
      <label v-for="[key, label] in filters" :key="key">{{ label }}
        <input v-model="draft[key]" :inputmode="key === 'requestId' ? 'text' : 'numeric'" maxlength="80">
      </label>
      <button class="secondary" type="submit">查询</button>
    </form>
    <p v-if="loading" role="status">正在读取诊断…</p>
    <p v-else-if="error" role="alert">{{ error }} <button type="button" @click="reload">重新查询</button></p>
    <template v-else-if="data">
      <p v-if="!data.items.length">没有符合条件的生成任务。</p>
      <details v-for="job in data.items" :key="job.jobId">
        <summary>任务 #{{ job.jobId }} · {{ job.status }} · {{ job.phase }}</summary>
        <dl class="management-facts">
          <dt>请求 ID</dt><dd>{{ job.requestId }}</dd>
          <dt>绘本 / 版本</dt><dd>{{ job.storybookId ?? '—' }} / {{ job.storyVersionId ?? '—' }}</dd>
          <dt>总页 / AI 成功 / 模板降级</dt><dd>{{ job.totalPages }} / {{ job.aiPages }} / {{ format(job.fallbackPages) }}</dd>
          <dt>文字 / 图片尝试</dt><dd>{{ job.textAttempts }} / {{ job.imageAttempts }}</dd>
          <dt>失败页 / 结果未确认的调用</dt><dd>{{ format(job.failedPages) }} / {{ job.unconfirmedCalls }}</dd>
          <dt>已确认供应商图片用量</dt><dd>{{ format(job.confirmedProviderImages) }}</dd>
          <dt>实际费用</dt><dd>{{ format(job.actualCost) }}</dd>
        </dl>
        <h3>文字阶段</h3>
        <dl v-if="job.text" class="management-facts">
          <template v-for="[key, label] in textFields" :key="key">
            <dt>{{ label }}</dt><dd>{{ format(job.text[key]) }}</dd>
          </template>
        </dl>
        <p v-else>暂未接入</p>
        <h3>逐页插画</h3>
        <p v-if="!job.pages.length">暂未接入</p>
        <details v-for="item in job.pages" :key="item.pageNumber">
          <summary>第 {{ item.pageNumber }} 页 · {{ item.status }}<template v-if="item.reason"> · {{ item.reason }}</template></summary>
          <h4 v-if="item.retry">首次请求 · {{ item.initialReason }}</h4>
          <dl class="management-facts">
            <template v-for="[key, label] in imageFields" :key="key">
              <dt>{{ label }}</dt><dd>{{ format(item.diagnostic?.[key]) }}</dd>
            </template>
          </dl>
          <template v-if="item.retry">
            <h4>单页重试</h4>
            <dl class="management-facts">
              <dt>结果原因</dt><dd>{{ item.retry.reason ?? '完成' }}</dd>
              <template v-for="[key, label] in imageFields" :key="key">
                <dt>{{ label }}</dt><dd>{{ format(item.retry.diagnostic?.[key]) }}</dd>
              </template>
            </dl>
          </template>
        </details>
      </details>
      <div v-if="page > 1 || data.hasMore">
        <button class="secondary" type="button" :disabled="page === 1" @click="page--">上一页</button>
        第 {{ page }} 页
        <button class="secondary" type="button" :disabled="!data.hasMore" @click="page++">下一页</button>
      </div>
    </template>
  </section>
</template>
