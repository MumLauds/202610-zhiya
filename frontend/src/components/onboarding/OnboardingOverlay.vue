<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { ageLabels } from '../../data/bookMetadata'
import { emptyProfile, profilePayload } from '../../data/profileForm'
import { describeApiError } from '../../api/client'
import { useOnboarding } from '../../composables/useOnboarding'
import { vModalFocus } from '../modalFocus'
import ProfileAvatar from '../ProfileAvatar.vue'
import ProfileFields from './ProfileFields.vue'
import OnboardingProgress from './OnboardingProgress.vue'
import yayaBook from '../../assets/yaya-onboarding/book.webp'
import yayaWelcome from '../../assets/yaya-onboarding/welcome.webp'
import './onboarding.css'

const props = defineProps({
  profiles: { type: Array, default: () => [] }, selectedId: Number, accountId: Number,
  saveProfile: { type: Function, required: true }, selectProfile: { type: Function, required: true },
})
const flow = useOnboarding()
const step = computed(() => flow.overlay.value)
const selected = ref(null)
const saving = ref(false)
const error = ref('')
const form = reactive({ ...emptyProfile })
const number = { welcome: 1, profiles: 2, books: 3 }
const canResume = computed(() => ['PAUSED', 'IN_PROGRESS'].includes(flow.account.value.status) ||
  ['PAUSED', 'IN_PROGRESS'].includes(flow.profileProgress.value))
const help = [
  ['认识知芽', '为孩子选一本绘本，在亲子共读中一起听、看和交流。'],
  ['建立儿童档案', '在个人中心的儿童档案里创建或切换孩子，填写年龄和阅读兴趣。'],
  ['开始共读', '在绘本馆选书，点开详情后开始阅读。'],
  ['和芽芽交流', '共读时可听芽芽提问，也可以通过文字或语音和它聊一聊。'],
  ['查看阅读小结', '结束共读后打开本次小结，也可在成长记录里回看。'],
  ['管理记忆小屋', '在个人中心进入记忆小屋。由家长为各档案单独决定是否授权，随时可撤回。'],
  ['使用创作工坊', '用自己的点子创作绘本，家长审核通过后可以一起读。'],
]
watch([step, () => props.accountId], () => {
  selected.value = props.selectedId || props.profiles[0]?.childProfileId || null
  error.value = ''
  saving.value = false
  Object.assign(form, emptyProfile)
})
watch(() => props.profiles, profiles => {
  if (!profiles.some(profile => profile.childProfileId === selected.value)) {
    selected.value = profiles.find(profile => profile.childProfileId === props.selectedId)?.childProfileId ??
      profiles[0]?.childProfileId ?? null
  }
})
function dismiss() { if (!saving.value) flow.pause() }
function useExisting() {
  if (saving.value || !props.profiles.some(profile => profile.childProfileId === selected.value)) return
  props.selectProfile(selected.value)
  flow.useProfile(selected.value)
}
async function create() {
  if (saving.value) return
  const owner = props.accountId
  saving.value = true
  error.value = ''
  try {
    const profile = await props.saveProfile(profilePayload(form))
    if (owner !== props.accountId || step.value !== 'profiles') return
    if (!profile || !flow.useProfile(profile.childProfileId)) error.value = '没有读回新档案，请在儿童档案中确认后继续。'
  } catch (failure) {
    if (owner === props.accountId) error.value = describeApiError(failure)
  } finally {
    if (owner === props.accountId) saving.value = false
  }
}
</script>

<template>
  <Teleport to="body">
    <div v-if="step" class="guide-backdrop" @click.self="dismiss">
      <section :key="step" v-modal-focus="dismiss" role="dialog" aria-modal="true" aria-labelledby="onboarding-title"
        class="guide-paper" :class="{ 'guide-paper--wide': step === 'profiles', 'guide-paper--help': step === 'guide' }">
        <header class="guide-top">
          <OnboardingProgress v-if="number[step]" :step="number[step]" />
          <button class="guide-close" type="button" :disabled="saving" aria-label="关闭使用指南" @click="dismiss">×</button>
        </header>

        <template v-if="step === 'profiles'">
          <h2 id="onboarding-title" tabindex="-1" data-modal-initial-focus>先为孩子建立一个阅读档案</h2>
          <p class="guide-lead">选一个已有档案，或为孩子创建一个新的阅读空间。</p>
          <div class="guide-profile-layout">
            <fieldset v-if="profiles.length" class="guide-profile-panel">
              <legend>选择已有档案</legend>
              <label v-for="profile in profiles" :key="profile.childProfileId" class="guide-profile-option"
                :class="{ selected: selected === profile.childProfileId }">
                <input v-model="selected" type="radio" name="onboarding-profile" :value="profile.childProfileId" :disabled="saving">
                <ProfileAvatar kind="child" :nickname="profile.nickname || '童'" />
                <span><strong>{{ profile.nickname || '儿童档案' }}</strong><small>{{ ageLabels[profile.ageBand] }}</small></span>
              </label>
              <button class="guide-button guide-button--quiet" type="button" :disabled="!selected || saving" @click="useExisting">使用已有档案</button>
            </fieldset>
            <div v-else class="guide-profile-empty">
              <img class="guide-character" :src="yayaBook" alt="" width="178" height="178">
              <p>先告诉芽芽孩子喜欢什么，一起挑一本绘本。</p>
            </div>
            <form class="guide-profile-panel guide-profile-form" @submit.prevent="create">
              <h3>创建新档案</h3>
              <ProfileFields :form="form" :disabled="saving" />
              <p v-if="error" class="guide-error" role="alert">{{ error }}</p>
              <p v-if="profiles.length" class="guide-tip-copy">告诉芽芽孩子喜欢什么，就能更容易找到合适的绘本。</p>
              <button class="guide-button" type="submit" :disabled="saving">{{ saving ? '正在创建…' : '创建档案 →' }}</button>
            </form>
          </div>
          <button class="guide-text-button" type="button" :disabled="saving" @click="dismiss">暂时跳过</button>
        </template>

        <template v-else-if="step === 'guide'">
          <h2 id="onboarding-title" tabindex="-1" data-modal-initial-focus>使用指南</h2>
          <div class="guide-help">
            <details v-for="[title, copy] in help" :key="title">
              <summary>{{ title }}</summary><p>{{ copy }}</p>
            </details>
          </div>
          <div class="guide-actions">
            <button v-if="canResume" class="guide-button" type="button" @click="flow.resume">继续新手引导 →</button>
            <button class="guide-button" :class="{ 'guide-button--quiet': canResume }" type="button" @click="flow.restart">重新体验新手引导</button>
          </div>
        </template>

        <div v-else class="guide-illustrated">
          <img class="guide-character" :src="step === 'welcome' ? yayaWelcome : yayaBook" alt="" width="240" height="240">
          <div class="guide-copy">
            <h2 id="onboarding-title" tabindex="-1" data-modal-initial-focus>{{ step === 'welcome' ? '欢迎来到知芽' : '选一本绘本，开始第一次共读' }}</h2>
            <p v-if="step === 'welcome'">知芽是一个陪伴家庭<strong>共读绘本</strong>的温暖空间。和孩子一起读故事、<strong>与芽芽互动</strong>，把点滴成长留在阅读记录里。</p>
            <p v-else>用年龄和主题找一找，选一本孩子喜欢的绘本。打开详情，点<strong>开始阅读</strong>，就能和芽芽一起读故事。</p>
            <div class="guide-actions">
              <button v-if="step === 'welcome'" class="guide-button" type="button" @click="flow.explore">开始探索 →</button>
              <button v-else class="guide-button" type="button" @click="flow.chooseBooks">去选绘本 →</button>
              <button class="guide-button guide-button--quiet" type="button" @click="dismiss">暂时跳过</button>
            </div>
          </div>
        </div>
      </section>
    </div>
  </Teleport>
</template>
