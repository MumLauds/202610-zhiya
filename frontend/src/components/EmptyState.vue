<script setup>
defineProps({
  title: { type: String, required: true },
  description: { type: String, default: '' },
  symbol: { type: String, default: '' },
})
</script>

<template>
  <section class="empty-state" :aria-label="title">
    <span v-if="symbol" aria-hidden="true">{{ symbol }}</span>
    <div>
      <h2>{{ title }}</h2>
      <p v-if="description">{{ description }}</p>
      <slot />
    </div>
  </section>
</template>
