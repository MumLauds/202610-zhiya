<script setup>
defineProps({ sticker: { type: Object, required: true } })
</script>
<template>
  <span class="reading-sticker">
    <img :src="sticker.url" :alt="sticker.label" width="60" height="60" />
    <small v-if="sticker.badge" aria-hidden="true">{{ sticker.badge }}</small>
  </span>
</template>
<style scoped>
.reading-sticker { position: relative; display: inline-block; vertical-align: middle; width: 3.75rem; height: 3.75rem; }
.reading-sticker img { width: 100%; height: 100%; object-fit: contain; }
.reading-sticker small { position: absolute; bottom: 0; right: 0; border-radius: .5em; padding: 0 .3em; background: #fbecd0; color: #69442a; font-size: .62rem; line-height: 1.4; }
</style>
