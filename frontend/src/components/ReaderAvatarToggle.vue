<script setup>
import { avatar3d, toggleYayaAvatar } from '../data/yayaAvatarPreference'
</script>

<template>
  <button class="reader-avatar-toggle" type="button" role="switch" aria-label="使用 3D 芽芽"
    :aria-checked="avatar3d" @click="toggleYayaAvatar">
    芽芽形象 <strong>{{ avatar3d ? '3D' : '2D' }}</strong>
  </button>
</template>

<style scoped>
.reader-avatar-toggle {
  display: inline-flex; align-items: center; gap: .45rem; min-height: 44px;
  padding: .3rem .55rem; border: 1px solid #d9dfc9; border-radius: .65rem;
  background: #f4f5eb; color: #375944; font-size: .8rem; white-space: nowrap;
}
.reader-avatar-toggle strong { padding: .12rem .36rem; border-radius: .4rem; background: #e1ead7; }
</style>
