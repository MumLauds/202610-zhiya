<script setup>
import { computed } from 'vue'
import { avatarPresets } from '../data/guardianAvatar'

const props = defineProps({
  avatar: { type: String, default: '' },
  nickname: { type: String, default: '' },
})

const presetIndex = computed(() => avatarPresets.findIndex(([id]) => id === props.avatar))
const initial = computed(() => Array.from(props.nickname?.trim() || '')[0] || '知')
</script>

<template>
  <span class="guardian-avatar" aria-hidden="true">
    <span v-if="presetIndex >= 0" class="guardian-avatar-image guardian-avatar-preset"
          :style="{ backgroundPosition: (presetIndex % 3) * 50 + '% ' + Math.floor(presetIndex / 3) * 100 + '%' }" />
    <img v-else-if="avatar" class="guardian-avatar-image" :src="avatar" alt="">
    <span v-else>{{ initial }}</span>
  </span>
</template>

<style scoped>
.guardian-avatar { display: inline-grid; place-items: center; overflow: hidden; border-radius: 50%; }
.guardian-avatar-image { width: 100%; height: 100%; object-fit: cover; }
.guardian-avatar-preset {
  background-image: url("/assets/guardian-avatar-presets.webp");
  background-size: 300% 200%;
  background-repeat: no-repeat;
}
</style>
