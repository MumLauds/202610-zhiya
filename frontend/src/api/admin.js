import { apiRequest, createClientEventId, readCsrfCookie } from './client'

const uncertainWrites = new Map()
let adminSession = ''

async function writeAdmin(path, method, body) {
  const session = readCsrfCookie()
  if (session !== adminSession) {
    uncertainWrites.clear()
    adminSession = session
  }
  const signature = JSON.stringify([method, path, body])
  const key = uncertainWrites.get(signature) || createClientEventId('admin')
  try {
    const result = await apiRequest(path, { method, body, headers: { 'Idempotency-Key': key } })
    if (session === adminSession) uncertainWrites.delete(signature)
    return result.data
  } catch (error) {
    if (session === adminSession) {
      if (!error.status || error.status >= 500) uncertainWrites.set(signature, key)
      else uncertainWrites.delete(signature)
    }
    throw error
  }
}

export async function readAdmin(path, filters = {}, signal) {
  const params = new URLSearchParams(Object.entries(filters).filter(([, value]) => value !== '' && value != null))
  const result = await apiRequest(`/admin/${path}${params.size ? '?' + params : ''}`, { cache: 'no-store', signal })
  return result.data
}

export function listAdminStoryVersions({ page = 1, pageSize = 50, ...filters } = {}) {
  return readAdmin('story-versions', { page, pageSize, ...filters })
}

export function probeIllustration() {
  return apiRequest('/admin/illustration-probe', { method: 'POST', body: { confirmCharge: true } })
}

export async function createAdminStory(payload) {
  return writeAdmin('/admin/storybooks', 'POST', payload)
}

export function saveEditionReview(versionId, review) {
  return writeAdmin(`/admin/original-editions/${versionId}/review`, 'PUT', review)
}

export async function updateAdminStoryStatus(versionId, status, { expectedCurrentVersionId, reviewedPageNumbers } = {}) {
  return writeAdmin(`/admin/story-versions/${versionId}`, 'PATCH', { status, expectedCurrentVersionId, reviewedPageNumbers })
}

export function listAdminKnowledge({ page = 1, pageSize = 50, ...filters } = {}) {
  return readAdmin('knowledge-items', { page, pageSize, ...filters })
}

export async function createAdminKnowledge(payload) {
  return writeAdmin('/admin/knowledge-items', 'POST', payload)
}

export async function updateAdminKnowledge(knowledgeId, payload) {
  return writeAdmin(`/admin/knowledge-items/${knowledgeId}`, 'PATCH', payload)
}
