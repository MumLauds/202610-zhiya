import { apiRequest } from './client'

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

export async function generateStory(payload) {
  const result = await apiRequest('/story-generations', {
    method: 'POST',
    body: payload,
    // Allow a separate image generation window for an explicit opt-in.
    timeoutMs: payload.generateIllustrations ? 120000 : 70000,
  })
  return result.data
}

export async function approveStoryVersion(versionId, versionNumber) {
  const result = await apiRequest(`/story-versions/${versionId}/approvals`, {
    method: 'POST',
    body: {
      versionNumber,
      reviewedAllBranches: true,
    },
  })
  return result.data
}
