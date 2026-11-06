<script setup lang="ts">
import { onMounted, ref } from "vue";
import RecommendationSection from "../components/RecommendationSection.vue";
import { fetchRecommendations } from "../api/client";
import { errorMessage } from "../api/errors";
import type { RecommendationResponse } from "../api/types";

const data = ref<RecommendationResponse | null>(null);
const error = ref("");
const input = ref("");
const interests = ref<string[]>([]);
const loading = ref(false);
const storageNotice = ref("");
let request = 0;
const storageKey = "podcastark.interests.v1";

function normalize(values: string[]): string[] {
  return [...new Map(values.map((value) => [value.trim().toLocaleLowerCase(), value.trim()])).values()].filter(Boolean);
}

function save() {
  try { localStorage.setItem(storageKey, JSON.stringify(interests.value)); }
  catch { storageNotice.value = "当前浏览器无法保存兴趣，本次选择仍可使用。"; }
}

async function load(labels?: string[]) {
  const current = ++request;
  loading.value = true;
  error.value = "";
  data.value = null;
  try {
    const result = await fetchRecommendations(labels?.length ? labels : undefined);
    if (current === request) data.value = result;
  } catch (cause) {
    if (current === request) error.value = errorMessage(cause);
  } finally {
    if (current === request) loading.value = false;
  }
}

function submit() {
  const labels = normalize(input.value.split(/[,，、;；\n]/));
  if (labels.length > 8 || labels.some((label) => label.length > 100)) {
    error.value = "最多选择 8 个兴趣，每个兴趣不超过 100 字。";
    return;
  }
  interests.value = labels;
  save();
  void load(labels);
}

function clear() {
  interests.value = [];
  input.value = "";
  save();
  void load();
}

onMounted(async () => {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(storageKey) || "[]");
    if (Array.isArray(stored) && stored.length <= 8
      && stored.every((item) => typeof item === "string" && item.length <= 100)) {
      interests.value = normalize(stored);
      input.value = interests.value.join("，");
    }
  } catch { storageNotice.value = "未能读取保存的兴趣，请重新选择。"; }
  await load(interests.value);
});
</script>

<template>
  <div>
    <h2>首页 · 智能发现</h2>
    <form class="card" @submit.prevent="submit">
      <label for="interests">你想听什么？</label>
      <p class="muted">填写最多 8 个兴趣，用逗号分隔。兴趣仅保存在当前浏览器，可随时清除。</p>
      <div class="row">
        <input id="interests" v-model="input" placeholder="例如 Python，数据分析，人工智能" style="flex: 1" />
        <button class="primary" :disabled="loading">按兴趣推荐</button>
        <button type="button" :disabled="loading" @click="clear">清除兴趣</button>
      </div>
      <p v-if="interests.length" class="muted">当前兴趣：{{ interests.join("、") }}</p>
      <p v-if="storageNotice" class="muted">{{ storageNotice }}</p>
    </form>
    <p v-if="loading" role="status">正在寻找相关内容…</p>
    <div v-if="error" class="skip" role="alert">
      <p>推荐暂时不可用：{{ error }}</p>
      <button :disabled="loading" @click="load()">先看最新上线</button>
    </div>
    <template v-if="data">
      <RecommendationSection
        v-for="section in data.sections"
        :key="section.type"
        :title="section.title"
        :items="section.items"
      />
      <p v-if="data.sections.length === 0" class="muted">暂无推荐（需先索引 episode）。</p>
    </template>
  </div>
</template>
