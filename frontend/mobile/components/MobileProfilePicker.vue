<script setup>
import YayaLoading from '../../src/components/YayaLoading.vue'
defineProps({
  profiles: { type: Array, required: true }, selectedId: Number, pending: Boolean, error: String, disabled: Boolean,
  label: { type: String, default: '儿童档案' },
})
defineEmits(['select', 'retry'])
</script>

<template>
  <YayaLoading v-if="pending" label="正在读取儿童档案…" />
  <div v-else-if="error" role="alert">{{ error }} <button class="text-button" type="button" @click="$emit('retry')">重试</button></div>
  <label v-else-if="profiles.length" class="family-profile">{{ label }}
    <select :value="selectedId ?? ''" :disabled="disabled" @change="$emit('select', Number($event.target.value))">
      <option disabled value="">请选择孩子</option>
      <option v-for="(profile, index) in profiles" :key="profile.childProfileId" :value="profile.childProfileId">{{ profile.nickname || ('孩子 ' + (index + 1)) }}</option>
    </select>
  </label>
  <div v-else class="empty-state compact"><strong>先为孩子建一份阅读档案</strong>
    <a href="/?entry=mobile#account/children">去创建儿童档案</a>
    <button class="text-button" type="button" @click="$emit('retry')">已创建，刷新档案</button>
  </div>
</template>
