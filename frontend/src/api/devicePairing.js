import { apiRequest } from './client'

// Explicit build-time isolated-demo gate. Server authorization remains authoritative.
export const devicePairingUiEnabled = import.meta.env?.VITE_ZHIYA_DEVICE_PAIRING_UI === 'true'
const root = '/devices/pairing-sessions'
const options = signal => ({ cache: 'no-store', timeoutMs: 6000, signal, redirect: 'error' })

export async function readPairing(sessionId, signal) {
  const result = await apiRequest(root + '?readingSessionId=' + encodeURIComponent(sessionId), options(signal))
  return result.data.pairing
}
export async function issuePairing(body, signal) {
  return (await apiRequest(root, { ...options(signal), method: 'POST', body })).data
}
export async function revokePairing(pairingId, signal) {
  await apiRequest(root + '/' + encodeURIComponent(pairingId), { ...options(signal), method: 'DELETE' })
}
export async function readDeviceSyncedSession(sessionId, signal) {
  return apiRequest('/reading-sessions/' + encodeURIComponent(sessionId) + '?view=device-sync', options(signal))
}
