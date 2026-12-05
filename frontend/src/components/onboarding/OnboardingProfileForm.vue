<script setup>
import { reactive, ref } from 'vue'
import { describeApiError } from '../../api/client'
import { emptyProfile, profilePayload } from '../../data/profileForm'
import { useOnboarding } from '../../composables/useOnboarding'
import ProfileFields from './ProfileFields.vue'
import YayaGuideBubble from './YayaGuideBubble.vue'

const props = defineProps({
  profiles: { type: Array, required: true },
  select: { type: Function, required: true },
  save: { type: Function, required: true },
})
const flow = useOnboarding()
const form = reactive({ ...emptyProfile })
const busy = ref(false)
const error = ref('')

function choose(id) {
  props.select(id)
  flow.useProfile(id)
}

async function create() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const profile = await props.save(profilePayload(form))
    if (profile && flow.overlay.value === 'profiles') choose(profile.childProfileId)
    else error.value = '暂时未读回新档案，请在儿童档案中确认。'
  } catch (failure) {
    error.value = describeApiError(failure)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="guide-profile-panel" aria-label="建立儿童档案">
    <YayaGuideBubble title="先为孩子准备一个阅读档案" dismiss="暂时看看" @dismiss="flow.pause">
      选一个已有档案，或者为孩子建一个。每个孩子都有自己的阅读进度。
    </YayaGuideBubble>
    <button v-for="profile in profiles" :key="profile.childProfileId" class="button button-ghost" type="button"
      :disabled="busy" @click="choose(profile.childProfileId)">使用{{ profile.nickname || '儿童档案' }}</button>
    <form class="guide-profile-form" @submit.prevent="create">
      <ProfileFields :form="form" :disabled="busy" />
      <p v-if="error" class="guide-error" role="alert">{{ error }}</p>
      <button class="guide-button" type="submit" :disabled="busy">创建档案</button>
    </form>
  </section>
</template>
