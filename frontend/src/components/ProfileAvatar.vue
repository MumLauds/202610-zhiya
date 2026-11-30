<script setup>
import { computed } from 'vue'
import { avatarPresets } from '../data/profileAvatar'

const props = defineProps({
  avatar: { type: String, default: '' },
  nickname: { type: String, default: '' },
  kind: { type: String, default: 'guardian' },
})

const presetIndex = computed(() => avatarPresets[props.kind].findIndex(([id]) => id === props.avatar))
const initial = computed(() => Array.from(props.nickname?.trim() || '')[0] || '知')
</script>

<template>
  <span class="profile-avatar-art" aria-hidden="true">
    <span v-if="presetIndex >= 0" class="profile-avatar-image profile-avatar-preset" :data-kind="kind"
          :style="{ backgroundPosition: (presetIndex % 3) * 50 + '% ' + Math.floor(presetIndex / 3) * 100 + '%' }" />
    <img v-else-if="avatar.startsWith('data:image/')" class="profile-avatar-image" :src="avatar" alt="">
    <span v-else>{{ initial }}</span>
  </span>
</template>

<style scoped>
.profile-avatar-art { display: inline-grid; place-items: center; overflow: hidden; border-radius: 50%; }
.profile-avatar-image { width: 100%; height: 100%; object-fit: cover; }
.profile-avatar-preset {
  background-image: url("/assets/guardian-avatar-presets.webp");
  background-size: 300% 200%;
  background-repeat: no-repeat;
}
.profile-avatar-preset[data-kind="child"] { background-image: url("/assets/child-avatar-presets.webp"); }
</style>
