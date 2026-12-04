<script setup>
defineProps({ step: { type: Number, required: true } })
</script>

<template>
  <div class="guide-progress" :aria-label="`第 ${step} 步，共 5 步`" role="img">
    <span aria-hidden="true">{{ step }}/5</span>
    <i v-for="dot in 5" :key="dot" :class="{ reached: dot <= step }" aria-hidden="true" />
  </div>
</template>
