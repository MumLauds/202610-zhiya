import { ref } from 'vue'

const key = 'zhiya.reader.avatar3d'
export const avatar3d = ref(true)
try {
  const saved = localStorage.getItem(key)
  avatar3d.value = saved === null
    ? JSON.parse(localStorage.getItem('zhiya.reader.sound') || '{}')?.avatar3d !== false
    : saved !== 'false'
} catch { /* Storage may be unavailable. */ }

export function toggleYayaAvatar() {
  avatar3d.value = !avatar3d.value
  try { localStorage.setItem(key, String(avatar3d.value)) } catch { /* Keep the in-memory preference. */ }
}
