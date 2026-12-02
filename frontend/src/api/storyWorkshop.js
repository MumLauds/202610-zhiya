import { ApiError, apiRequest } from './client'

export async function getIllustrationCapability(signal) {
  const result = await apiRequest('/health?includeIllustration=true', { cache: 'no-store', signal })
  return result?.data?.illustration
}

export async function listCreations({ status, page, signal }) {
  const query = new URLSearchParams({ page: String(page) })
  if (status) query.set('status', status)
  const result = await apiRequest(`/story-generations?${query}`, { signal })
  return result.data
}

export async function getReviewDraft(versionId, signal) {
  const result = await apiRequest(`/story-generations/${versionId}`, { signal })
  return result.data
}

export async function listGenerationJobs(page, signal) {
  return (await apiRequest(`/story-generation-jobs?page=${page}`, { cache: 'no-store', signal })).data
}

export function generationProgress(job) {
  if (job.phase === 'IMAGE') {
    const page = job.pages?.find(item => item.status === 'GENERATING' || item.status === 'PENDING')
    return page ? `正在绘制第 ${page.pageNumber} 页插画` : '正在绘制插画'
  }
  if (job.phase === 'FINALIZE') return '正在整理绘本'
  if (job.phase === 'TEXT') return job.usage?.textAttempts ? '正在构思故事' : '已进入生成队列'
  if (job.status === 'SUCCEEDED' && job.pages?.some(page => ['FAILED', 'UNKNOWN'].includes(page.status))) return '正文已保存 · 插画未完成'
  return { SUCCEEDED: job.reviewable ? '等待家长审核' : '草稿已生成', FAILED: '故事暂时没有生成成功', UNKNOWN: '文字生成结果未知' }[job.status]
}

export const illustrationPageLabel = {
  PENDING: '等待绘制', GENERATING: '正在绘制', SUCCEEDED: 'AI 插画已完成',
  FAILED: '插画未生成', UNKNOWN: '插画结果未确认',
  FALLBACK: '历史模板插画', TEMPLATE: '模板插画', NONE: '纯文字',
}

export const illustrationFailureLabel = {
  IMAGE_NOT_CONFIGURED: 'AI 插画服务尚未配置',
  IMAGE_AUTH_FAILED: 'AI 插画服务鉴权失败',
  IMAGE_RATE_LIMITED: 'AI 插画服务暂时限流',
  IMAGE_PROVIDER_TIMEOUT: 'AI 插画请求超时',
  IMAGE_OUTCOME_UNKNOWN: 'AI 插画请求结果未确认',
  IMAGE_PROVIDER_ERROR: 'AI 插画服务异常',
  IMAGE_RESULT_INVALID: 'AI 插画返回结果不完整',
  IMAGE_DOWNLOAD_FAILED: '插画下载失败',
  IMAGE_DECODE_FAILED: '插画文件无法读取',
  IMAGE_STORAGE_FAILED: '插画保存失败',
  ILLUSTRATION_METADATA_INVALID: '插画描述无效',
  ILLUSTRATION_SCENE_MISSING: '缺少插画场景',
  ILLUSTRATION_CAST_MISMATCH: '插画角色与故事不一致',
  ILLUSTRATION_ROLE_MISSING: '缺少插画角色档案',
}

export async function retryGenerationPage(jobId, pageNumber, signal) {
  return (await apiRequest(`/story-generation-jobs/${jobId}/pages/${pageNumber}/retry`, {
    method: 'POST', signal,
  })).data
}

export async function getGenerationJob(id, signal) {
  return (await apiRequest(`/story-generation-jobs/${id}`, { cache: 'no-store', signal })).data
}

export async function generateStory(payload, observe) {
  if (observe) {
    let job = (await apiRequest('/story-generation-jobs', { method: 'POST', body: payload })).data
    // The same key may refer to a draft completed through the synchronous API.
    if (job.storyVersionId) return job
    while (job.status === 'RUNNING') {
      if (!observe(job)) throw new DOMException('Workshop changed', 'AbortError')
      await new Promise(resolve => setTimeout(resolve, 1000))
      if (!observe(job)) throw new DOMException('Workshop changed', 'AbortError')
      try {
        job = await getGenerationJob(job.jobId)
      } catch (cause) {
        if (cause.status === 401 || cause.status === 403 || cause.status === 404) throw cause
        throw new ApiError('任务进度暂时不可用，可稍后查询', { code: 'REQUEST_IN_PROGRESS', retryable: true })
      }
    }
    if (job.result) {
      if (!observe(job)) throw new DOMException('Workshop changed', 'AbortError')
      return job.result
    }
    const error = new ApiError(job.error?.message || '生成任务已结束', { code: job.error?.code, status: job.httpStatus })
    error.workshopStatus = job.status
    error.workshopJob = job
    throw error
  }
  const result = await apiRequest('/story-generations', {
    method: 'POST',
    body: payload,
    // Allow a separate image generation window for an explicit opt-in.
    timeoutMs: payload.illustrationMode === 'AI' || payload.generateIllustrations ? 120000 : 70000,
  })
  return result.data
}

export async function approveStoryVersion(versionId, versionNumber, illustrationReviewToken) {
  const result = await apiRequest(`/story-versions/${versionId}/approvals`, {
    method: 'POST',
    body: {
      versionNumber,
      reviewedAllBranches: true,
      ...(illustrationReviewToken ? { illustrationReviewToken } : {}),
    },
  })
  return result.data
}
