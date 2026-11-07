<script setup lang="ts">
import { ref, watch } from "vue";
import AppIcon from "./AppIcon.vue";

const props = defineProps<{ query?: string; mode?: "keyword" | "semantic" | "hybrid"; metadata?: boolean }>();

const emit = defineEmits<{
  (e: "search", payload: { q: string; mode: "keyword" | "semantic" | "hybrid" }): void;
}>();

const q = ref("");
const mode = ref<"keyword" | "semantic" | "hybrid">("hybrid");
watch(() => props.query, (value) => { q.value = value || ""; }, { immediate: true });
watch(() => props.mode, (value) => { mode.value = value || "hybrid"; }, { immediate: true });

function submit() {
  const text = q.value.trim();
  if (text) emit("search", { q: text, mode: mode.value });
}
</script>

<template>
  <form class="search-box" role="search" aria-label="检索声音" @submit.prevent="submit">
    <AppIcon name="search" :size="23" />
    <input
      v-model="q"
      aria-label="搜索内容"
      maxlength="500"
      placeholder="输入问题、关键词，或你记得的一句话"
    />
    <select v-model="mode" aria-label="检索方式" :disabled="metadata">
      <option value="hybrid">混合检索</option>
      <option value="semantic">语义检索</option>
      <option value="keyword">关键词检索</option>
    </select>
    <button class="primary" type="submit">搜索</button>
  </form>
</template>

<style scoped>
.search-box { display: flex; align-items: center; gap: 15px; background: var(--surface); border: 1px solid var(--line-strong); border-radius: 12px; padding: 8px 9px 8px 21px; margin-bottom: 18px; min-height: 65px; }
.search-box > .app-icon { color: var(--accent); }
.search-box:has(input:focus-visible) { outline: 2px solid var(--accent); outline-offset: 2px; }
input { flex: 1; border: 0; padding: 5px 0; background: transparent; min-width: 0; font-size: 16px; }
input:focus-visible { outline: 0; }
select { font-size: 13px; max-width: 150px; }
button { border-radius: 8px; min-width: 77px; min-height: 46px; }
@media (max-width: 760px) {
  .search-box { display: grid; grid-template-columns: 23px minmax(0, 1fr) auto; gap: 7px 11px; padding: 10px 12px; }
  input { grid-column: 2 / -1; min-height: 44px; font-size: 16px; }
  select { grid-column: 1 / 3; grid-row: 2; max-width: 100%; width: 100%; }
  button { grid-column: 3; grid-row: 2; min-height: 44px; min-width: 72px; }
}
</style>
