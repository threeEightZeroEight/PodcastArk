<script setup lang="ts">
import { ref } from "vue";

const emit = defineEmits<{
  (e: "search", payload: { q: string; mode: "keyword" | "semantic" | "hybrid" }): void;
}>();

const q = ref("");
const mode = ref<"keyword" | "semantic" | "hybrid">("hybrid");

function submit() {
  const text = q.value.trim();
  if (text) emit("search", { q: text, mode: mode.value });
}
</script>

<template>
  <div class="card row">
    <input
      v-model="q"
      style="flex: 1; min-width: 200px"
      placeholder="搜索播客片段…（Enter 检索）"
      @keyup.enter="submit"
    />
    <select v-model="mode">
      <option value="hybrid">混合 hybrid</option>
      <option value="semantic">语义 semantic</option>
      <option value="keyword">关键词 keyword</option>
    </select>
    <button class="primary" @click="submit">搜索</button>
  </div>
</template>