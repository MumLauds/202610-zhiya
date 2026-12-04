import { apiRequest } from './client'

export async function createReadingSession(payload) {
  const result = await apiRequest('/reading-sessions', {
    method: 'POST',
    body: {
      mode: 'PARENT_CHILD',
      ...payload,
    },
  })
  return result.data
}

export async function listReadingSessions(page = 1, pageSize = 30, childProfileId, { signal } = {}) {
  const params = new URLSearchParams({ page, pageSize })
  if (childProfileId) params.set('childProfileId', childProfileId)
  const result = await apiRequest(`/reading-sessions?${params}`, { signal })
  return result.data.items
}

export async function getReadingSession(sessionId) {
  const result = await apiRequest(`/reading-sessions/${sessionId}`)
  return result.data
}

export async function getDeletionStatus(sessionId) {
  const result = await apiRequest(`/reading-sessions/${sessionId}?view=deletion-status`, { cache: 'no-store' })
  return result?.data?.exists
}

export async function addReadingEvent(sessionId, payload) {
  const result = await apiRequest(`/reading-sessions/${sessionId}/events`, {
    method: 'POST',
    body: payload,
  })
  return result.data
}

export async function requestReadingGuidance(sessionId, payload) {
  const result = await apiRequest(`/reading-sessions/${sessionId}/guidance`, {
    method: 'POST',
    body: payload,
  })
  return result.data
}

export async function askReadingQuestion(sessionId, payload) {
  const result = await apiRequest(`/reading-sessions/${sessionId}/questions`, { method: 'POST', body: payload })
  return result.data
}

export async function chooseReadingBranch(sessionId, payload) {
  const result = await apiRequest(`/reading-sessions/${sessionId}/branches`, {
    method: 'POST',
    body: payload,
  })
  return result.data
}

export async function completeReadingSession(sessionId, payload) {
  const result = await apiRequest(`/reading-sessions/${sessionId}/completions`, {
    method: 'POST',
    body: payload,
  })
  return result.data
}

export async function deleteReadingSession(sessionId) {
  await apiRequest(`/reading-sessions/${sessionId}`, {
    method: 'DELETE',
  })
}

export async function updateReadingMode(sessionId, payload) {
  const result = await apiRequest(`/reading-sessions/${sessionId}/mode-settings`, {
    method: 'PUT',
    body: payload,
  })
  return result.data
}
