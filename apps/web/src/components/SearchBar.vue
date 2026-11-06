<script setup lang="ts">
import { ref, watch } from "vue";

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
  <div class="card row">
    <input
      v-model="q"
      aria-label="搜索内容"
      maxlength="500"
      style="flex: 1; min-width: 200px"
      placeholder="搜索播客片段…（Enter 检索）"
      @keyup.enter="submit"
    />
    <select v-model="mode" aria-label="检索方式" :disabled="metadata">
      <option value="hybrid">混合 hybrid</option>
      <option value="semantic">语义 semantic</option>
      <option value="keyword">关键词 keyword</option>
    </select>
    <button class="primary" @click="submit">搜索</button>
  </div>
</template>
