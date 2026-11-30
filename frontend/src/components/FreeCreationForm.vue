<script setup>
defineProps({ disabled: Boolean })
const brief = defineModel({ type: String, default: '' })

const ideas = [
  ['雨后的小邮差', '一只怕打雷的小兔，在雨后帮蜗牛把信送到花园另一头。结尾温暖，留一点惊喜。'],
  ['月亮借来一盏灯', '小熊发现月亮忘了带灯，于是和小狐狸出门寻找会发光的小石头。'],
]
</script>

<template>
  <div class="free-creation">
    <label for="workshop-free-brief">你想创作怎样的故事？</label>
    <textarea id="workshop-free-brief" v-model="brief" :disabled="disabled" maxlength="200" rows="5"
      required placeholder="写下角色、情节或想要的结局，一句话也可以。" />
    <div class="brief-detail"><small>请勿填写姓名、学校或联系方式。</small><small>{{ brief.length }} / 200</small></div>
    <div class="free-ideas">
      <small>试试这些灵感</small>
      <button v-for="[name, idea] in ideas" :key="name" type="button" :disabled="disabled" @click="brief = idea">{{ name }}</button>
    </div>
  </div>
</template>

<style scoped>
.free-creation { display: grid; gap: 8px; }
.free-creation label { font-size: 14px; font-weight: 700; }
.free-creation textarea { width: 100%; padding: 12px; border: 1px solid var(--line); border-radius: 13px; background: #fffdf8; color: var(--ink); font: inherit; resize: vertical; }
.brief-detail { display: flex; justify-content: space-between; gap: 8px; color: var(--muted); }
.free-ideas { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; color: var(--muted); }
.free-ideas small { flex-basis: 100%; }
.free-ideas button { padding: 6px 10px; border: 1px solid var(--line); border-radius: 999px; background: #fbf4e7; color: var(--brown); font-size: 12px; }
</style>
