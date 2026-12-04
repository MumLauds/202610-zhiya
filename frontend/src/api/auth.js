import { apiRequest } from './client'

export function checkHealth() {
  return apiRequest('/health', { timeoutMs: 3000 })
}

export function login(account, password) {
  return apiRequest('/auth/sessions', {
    method: 'POST',
    body: { account, password },
  })
}

export function register(account, password) {
  return apiRequest('/auth/registrations', {
    method: 'POST',
    body: { account, password },
  })
}

export async function currentIdentity({ signal } = {}) {
  const result = await apiRequest('/auth/sessions/current', { cache: 'no-store', signal, timeoutMs: 8000 })
  return result.data
}

export function logout() {
  return apiRequest('/auth/sessions/current', { method: 'DELETE' })
}

export function deleteGuardianAccount(password, expectedAccountId) {
  return apiRequest('/auth/account-deletion', {
    method: 'POST',
    body: { password, expectedAccountId, confirmation: 'DELETE_MY_FAMILY' },
  })
}

export async function parentUnlock(account, password) {
  const result = await apiRequest('/auth/parent-unlocks', {
    method: 'POST',
    body: { account, password },
  })
  return result.data
}
