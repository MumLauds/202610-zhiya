<script setup>
import { ref, useId } from 'vue'
import AccountIcon from './AccountIcon.vue'
import ProfileAvatar from './ProfileAvatar.vue'
import { vModalFocus } from './modalFocus'
import { avatarPresets, prepareProfileAvatar } from '../data/profileAvatar'

const props = defineProps({
  avatar: { type: String, default: '' },
  nickname: { type: String, default: '' },
  kind: { type: String, default: 'guardian' },
  save: { type: Function, required: true },
})
const emit = defineEmits(['close', 'saved'])
const heading = useId()
const fileInput = ref(null)
const selected = ref(props.avatar)
const error = ref('')
const pending = ref(false)

function close() {
  emit('close')
}

function choose(value) {
  selected.value = value
  error.value = ''
}

async function upload(event) {
  const input = event.target
  const file = input.files?.[0]
  input.value = ''
  if (!file || pending.value) return
  pending.value = true
  error.value = ''
  try {
    choose(await prepareProfileAvatar(file))
  } catch (cause) {
    error.value = cause.message
  } finally {
    pending.value = false
  }
}

function saveSelection() {
  if (pending.value || selected.value === props.avatar) return
  if (props.save(selected.value)) emit('saved')
  else error.value = '无法保存头像，请检查浏览器的存储设置后重试。'
}
</script>

<template>
  <div class="modal-backdrop" @click.self="close">
    <section v-modal-focus="close" class="modal-card profile-avatar-dialog" role="dialog" aria-modal="true" :aria-labelledby="heading">
      <div class="modal-head">
        <div>
          <h2 :id="heading" tabindex="-1" data-modal-initial-focus>{{ kind === 'child' ? '更换儿童头像' : '更换家长头像' }}</h2>
          <p v-if="kind === 'child'">为 {{ nickname }} 选择默认头像或上传图片。头像保存在当前浏览器。</p>
          <p v-else>选择一个默认头像，或上传自己的图片。头像保存在当前浏览器。</p>
        </div>
        <button class="modal-close" type="button" aria-label="关闭" @click="close">×</button>
      </div>
      <div class="profile-avatar-preview">
        <ProfileAvatar class="account-avatar" :avatar="selected" :nickname="nickname" :kind="kind" />
        <div>
          <button class="secondary" type="button" :disabled="pending" @click="fileInput.click()">
            <AccountIcon name="upload" />{{ pending ? '正在读取图片…' : '上传图片' }}
          </button>
          <input ref="fileInput" type="file" aria-label="上传头像图片" accept="image/jpeg,image/png,image/webp" hidden @change="upload">
          <p>JPG、PNG 或 WebP，最大 2 MB，居中裁成圆形。</p>
        </div>
      </div>
      <div class="profile-avatar-options" role="group" :aria-label="kind === 'child' ? '儿童默认头像' : '家长默认头像'">
        <button v-for="[id, label] in avatarPresets[kind]" :key="id" type="button" :disabled="pending" :aria-pressed="selected === id" @click="choose(id)">
          <ProfileAvatar class="account-avatar" :avatar="id" :kind="kind" /><span>{{ label }}</span>
        </button>
        <button type="button" :disabled="pending" :aria-pressed="selected === ''" @click="choose('')">
          <ProfileAvatar class="account-avatar" :nickname="nickname" /><span>昵称首字</span>
        </button>
      </div>
      <p v-if="error" class="form-error" role="alert">{{ error }}</p>
      <div class="modal-actions">
        <button class="secondary" type="button" @click="close">取消</button>
        <button class="primary" type="button" :disabled="pending || selected === avatar" @click="saveSelection">保存头像</button>
      </div>
    </section>
  </div>
</template>

<style scoped>
.profile-avatar-dialog { width: min(100%, 500px); max-height: calc(100dvh - 32px); overflow: auto; overscroll-behavior: contain; }
.profile-avatar-preview { display: flex; align-items: center; gap: 14px; margin-bottom: 16px; }
.profile-avatar-preview p { margin-top: 5px; font-size: .84rem; line-height: 1.5; color: var(--family-muted); }
.profile-avatar-options { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 7px; }
.profile-avatar-options button {
  display: grid; justify-items: center; gap: 6px; min-width: 0; padding: 7px 2px;
  color: var(--family-ink); background: var(--family-paper); border: 1px solid var(--family-line); border-radius: 12px; font-size: .83rem;
}
.profile-avatar-options .account-avatar { width: 44px; height: 44px; font-size: 1.3rem; }
.profile-avatar-options button[aria-pressed="true"] { border-color: var(--family-green); background: var(--family-sage); box-shadow: inset 0 0 0 1px var(--family-green); }
.profile-avatar-dialog .form-error { margin-top: 12px; }
@media (max-width: 390px) {
  .profile-avatar-options { grid-template-columns: repeat(3, minmax(0, 1fr)); }
}
</style>
