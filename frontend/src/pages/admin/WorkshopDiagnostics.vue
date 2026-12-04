<script setup>
import YayaLoading from '../../components/YayaLoading.vue'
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
  ['generated_text_valid', '完整输出格式'], ['story_schema_valid', '正文 Schema'],
  ['expected_page_count', '预期新增页数'], ['actual_page_count', '实际新增页数'], ['page_count_match', '新增页数匹配'],
  ['expected_choice_count', '预期选项数'], ['actual_choice_count', '实际选项数'], ['choice_count_match', '选项数匹配'],
  ['duplicate_choices', '选项重复'], ['structure_issue', '具体结构问题'],
  ['total_page_count', '总页数'], ['carried_page_count', '已读前文页数'], ['decision_page', '剧情决策页'],
  ['content_safety_passed', '内容安全校验'], ['reason', '文字失败原因'], ['terminal_reason', '任务最终失败原因'],
  ['illustration_metadata_valid', '插画元数据校验'], ['illustration_issue', '插画元数据问题'],
  ['scenes_shape', '场景字段类型'], ['scenes_count', '场景条数'],
  ['cast_shape', '名单字段类型'], ['cast_count', '逐页名单数'],
  ['profiles_shape', '档案字段类型'], ['profiles_count', '角色档案数'],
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
    <YayaLoading v-if="loading" label="正在读取诊断…" />
    <p v-else-if="error" role="alert">{{ error }} <button type="button" @click="reload">重新查询</button></p>
    <template v-else-if="data">
      <p v-if="!data.items.length">没有符合条件的生成任务。</p>
      <details v-for="job in data.items" :key="job.jobId">
        <summary>任务 #{{ job.jobId }} · {{ job.status }} · {{ job.phase }}</summary>
        <dl class="management-facts">
          <dt>请求 ID</dt><dd>{{ job.requestId }}</dd>
          <dt>绘本 / 版本</dt><dd>{{ job.storybookId ?? '—' }} / {{ job.storyVersionId ?? '—' }}</dd>
          <dt>总页 / AI 成功 / 模板降级</dt><dd>{{ job.totalPages }} / {{ job.aiPages }} / {{ format(job.fallbackPages) }}</dd>
          <dt>插画模式 / 结果</dt><dd>{{ format(job.illustrationMode) }} / {{ format(job.illustrationStatus) }}</dd>
          <dt>单页元数据修复次数</dt><dd>{{ job.metadataRepairAttempts ?? '—' }}</dd>
          <dt>文字 / 图片尝试</dt><dd>{{ job.textAttempts }} / {{ job.imageAttempts }}</dd>
          <dt>失败页 / 结果未确认的调用</dt><dd>{{ format(job.failedPages) }} / {{ job.unconfirmedCalls }}</dd>
          <dt>已确认供应商图片用量</dt><dd>{{ format(job.confirmedProviderImages) }}</dd>
          <dt>实际费用</dt><dd>{{ format(job.actualCost) }}</dd>
        </dl>
        <h3>文字阶段</h3>
        <dl v-if="job.text" class="management-facts">
          <template v-for="[key, label] in textFields" :key="key">
            <dt>{{ label }}</dt><dd>{{ key === 'duplicate_choices' && job.text[key] != null ? (job.text[key] ? '有' : '无') : format(job.text[key]) }}</dd>
          </template>
        </dl>
        <p v-else>暂未接入</p>
        <template v-if="job.text?.repair">
          <h4>文字结构修复</h4>
          <dl class="management-facts">
            <template v-for="[key, label] in textFields" :key="key">
              <dt>{{ label }}</dt><dd>{{ key === 'duplicate_choices' && job.text.repair[key] != null ? (job.text.repair[key] ? '有' : '无') : format(job.text.repair[key]) }}</dd>
            </template>
            <dt>实际费用</dt><dd>{{ format(job.text.repair.actualCost) }}</dd>
          </dl>
        </template>
        <h3>逐页插画</h3>
        <p v-if="!job.pages.length">暂未接入</p>
        <details v-for="item in job.pages" :key="item.pageNumber">
          <summary>第 {{ item.pageNumber }} 页 · {{ item.status }}<template v-if="item.reason"> · {{ item.reason }}</template></summary>
          <dl v-if="item.metadataChecks" class="management-facts">
            <dt>场景描述</dt><dd>{{ item.metadataChecks.scene ?? '通过' }}</dd>
            <dt>角色名单</dt><dd>{{ item.metadataChecks.cast ?? '通过' }}</dd>
            <dt>角色档案映射</dt><dd>{{ item.metadataChecks.profile ?? '通过' }}</dd>
            <dt>元数据修复前原因</dt><dd>{{ item.initialMetadataIssue ?? '—' }}</dd>
            <template v-if="item.automaticRepair"><dt>自动修复结果</dt><dd>{{ item.automaticRepair.reason ?? '通过' }}</dd></template>
            <dt>修复次数 / 结果</dt><dd>{{ item.repairAttempts ?? 0 }} / {{ item.repairInFlight ? '进行中' : item.repairReason ?? (item.repairAttempts ? '通过' : '—') }}</dd>
            <dt>修复模型 / 请求 ID</dt><dd>{{ item.repairDiagnostic?.model_name ?? '—' }} / {{ item.repairDiagnostic?.provider_request_id ?? '—' }}</dd>
            <dt>修复耗时（毫秒）</dt><dd>{{ item.repairDiagnostic?.duration_ms ?? '—' }}</dd>
            <dt>已提交图片请求</dt><dd>{{ item.providerDispatched ? '是' : '否' }}</dd>
          </dl>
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
