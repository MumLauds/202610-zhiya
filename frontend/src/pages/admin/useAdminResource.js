import { ref, watch } from 'vue'
import { readAdmin } from '../../api/admin'
import { describeApiError } from '../../api/client'

export function useAdminResource(path, filters) {
  const data = ref(null)
  const loading = ref(true)
  const error = ref('')
  const revision = ref(0)

  watch([path, filters, revision], async ([endpoint, params], _old, onCleanup) => {
    const controller = new AbortController()
    onCleanup(() => controller.abort())
    data.value = null
    error.value = ''
    if (!endpoint) {
      loading.value = false
      return
    }
    loading.value = true
    try {
      const result = await readAdmin(endpoint, params, controller.signal)
      if (!controller.signal.aborted) data.value = result
    } catch (cause) {
      if (!controller.signal.aborted) error.value = describeApiError(cause)
    } finally {
      if (!controller.signal.aborted) loading.value = false
    }
  }, { immediate: true })

  return { data, loading, error, reload: () => { revision.value += 1 } }
}
