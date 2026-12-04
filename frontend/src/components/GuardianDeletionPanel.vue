<script setup>
import { ref } from 'vue'
import { deleteGuardianAccount } from '../api/auth'
import { describeApiError } from '../api/client'
import { vModalFocus } from './modalFocus'

const props = defineProps({ accountId: { type: Number, required: true } })
const emit = defineEmits(['deleted'])
const open = ref(false)
const password = ref('')
const confirmed = ref(false)
const busy = ref(false)
const message = ref('')

function close() {
  if (busy.value) return
  open.value = false
  password.value = ''
  confirmed.value = false
  message.value = ''
}

async function submit() {
  if (busy.value || !confirmed.value || !password.value) return
  busy.value = true
  message.value = ''
  try {
    await deleteGuardianAccount(password.value, props.accountId)
  } catch (error) {
    message.value = describeApiError(error)
    return
  } finally {
    busy.value = false
    password.value = ''
  }
  const id = props.accountId
  try {
    const exact = [`zhiya.accountFavorites.${id}`, `zhiya.guardianAvatar.${id}`]
    const prefixes = ['zhiya.plan.', 'zhiya.readingActivity.', 'zhiya.childAvatar.'].map(key => `${key}${id}.`)
    for (const key of Object.keys(localStorage)) {
      if (exact.includes(key) || prefixes.some(prefix => key.startsWith(prefix))) localStorage.removeItem(key)
    }
  } finally {
    close()
    emit('deleted')
  }
}
</script>

<template>
  <button type="button" class="text-button" @click="open = true">注销家庭账号</button>
  <div v-if="open" class="modal-backdrop" @click.self="close">
    <section v-modal-focus="close" class="modal-card confirm-card" role="dialog" aria-modal="true" aria-labelledby="guardian-deletion-title">
      <form class="profile-form" @submit.prevent="submit">
        <h2 id="guardian-deletion-title" tabindex="-1" data-modal-initial-focus>注销家庭账号</h2>
        <p>确认后，家长和儿童都会退出。儿童档案、阅读记录、报告和私有原创绘本将被删除，无法恢复。</p>
        <p>受管备份的恢复期限为 30 天。恢复备份时会重新执行已确认的注销。</p>
        <label class="form-field"><span>当前家长密码</span><input v-model="password" type="password" autocomplete="current-password" minlength="8" maxlength="128" required :disabled="busy"></label>
        <label><input v-model="confirmed" type="checkbox" :disabled="busy"> 我已了解影响，确认注销这个家庭账号</label>
        <p v-if="message" class="form-error" role="alert">{{ message }}</p>
        <div class="modal-actions">
          <button class="secondary" type="button" :disabled="busy" @click="close">保留账号</button>
          <button class="danger" type="submit" :disabled="busy || !confirmed || !password">{{ busy ? '正在注销…' : '确认永久注销' }}</button>
        </div>
      </form>
    </section>
  </div>
</template>
