<script setup>
import { ageLabels } from '../../data/bookMetadata'
defineProps({ form: { type: Object, required: true }, disabled: Boolean, focusGoal: Boolean })
</script>

<template>
  <label class="form-field"><span>昵称</span><input v-model="form.nickname" maxlength="32" :disabled="disabled"></label>
  <label class="form-field"><span>年龄段</span>
    <select v-model="form.ageBand" :disabled="disabled">
      <option v-for="(label, band) in ageLabels" :key="band" :value="band">{{ label }}</option>
    </select>
  </label>
  <label class="form-field"><span>兴趣</span><input v-model="form.interests" placeholder="用顿号分隔，例如：动物、自然" :disabled="disabled"></label>
  <label class="form-field"><span>每日阅读分钟</span><input v-model.number="form.preferredMinutes" type="number" required min="1" max="30" :disabled="disabled" :data-modal-initial-focus="focusGoal || undefined"></label>
</template>
