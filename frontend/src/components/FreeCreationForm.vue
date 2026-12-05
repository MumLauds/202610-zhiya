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
    <label for="workshop-free-brief">我的故事想法</label>
    <textarea id="workshop-free-brief" v-model="brief" :disabled="disabled" maxlength="200" rows="9"
      required placeholder="写下角色、情节或想要的结局，一句话也可以。" />
    <div class="brief-detail"><small>请勿填写姓名、学校或联系方式。</small><small>{{ brief.length }} / 200</small></div>
    <div class="free-ideas">
      <span class="yaya-ideas-label">
        <span class="yaya-ideas-avatar"><img src="/assets/story-studio-yaya.webp" alt="" width="40" height="54"></span>
        芽芽的灵感
      </span>
      <button v-for="[name, idea] in ideas" :key="name" type="button" :disabled="disabled" @click="brief = idea">{{ name }}</button>
    </div>
  </div>
</template>

<style scoped>
.free-creation { display: grid; gap: 10px; }
.free-creation label { color: var(--studio-ink); font-size: 15px; font-weight: 700; }
.free-creation textarea { width: 100%; padding: 13px 14px; border: 1px solid #ded5c8; border-radius: 14px; background: #fffaf2; color: var(--studio-ink); font: inherit; line-height: 1.7; resize: vertical; transition: border-color .16s ease, box-shadow .16s ease, background-color .16s ease; }
.free-creation textarea:hover { border-color: #c8b9a6; }
.free-creation textarea:focus { border-color: #8fa687; background: #fffdf8; box-shadow: 0 0 0 3px rgba(70, 107, 81, .09); }
.brief-detail { display: flex; justify-content: space-between; gap: 8px; color: var(--studio-muted); }
.free-ideas { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; color: var(--studio-ink); }
.yaya-ideas-label { display: inline-flex; align-items: center; gap: 5px; font-size: 13px; font-weight: 700; }
.yaya-ideas-avatar { display: block; width: 33px; height: 33px; overflow: hidden; border: 1px solid #badaaa; border-radius: 50%; background: #fff; }
.yaya-ideas-avatar img { display: block; width: 43px; height: auto; max-width: none; margin: -2px 0 0 -6px; }
.free-ideas button { padding: 6px 11px; border: 1px solid #d9e2d2; border-radius: 999px; background: var(--studio-green-soft); color: var(--studio-green-deep); font-size: 12px; transition: border-color .16s ease, background-color .16s ease, transform .16s ease; }
.free-ideas button:hover:not(:disabled) { border-color: var(--studio-green); background: #eef4eb; transform: translateY(-1px); }
</style>
