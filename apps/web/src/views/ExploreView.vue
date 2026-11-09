<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import KnowledgeGraph from "../components/KnowledgeGraph.vue";
import TrendChart from "../components/TrendChart.vue";
import OpinionCompare from "../components/OpinionCompare.vue";
import AppIcon from "../components/AppIcon.vue";
import { fetchTopics, fetchTopicGraph, fetchTopicOpinions, fetchTopicTrend } from "../api/client";
import { errorMessage } from "../api/errors";
import type { GraphData, OpinionResponse, TrendResponse, TopicRef } from "../api/types";

const topics = ref<TopicRef[]>([]);
const catalogLoading = ref(true);
const domain = ref("");
const proposition = ref("");
const opinionLoading = ref(false);
const opinionError = ref("");
const loading = ref(false);
const router = useRouter();
const route = useRoute();
const topicId = computed(() => {
  const topic = route.query.topic;
  return typeof topic === "string" && topic ? topic : (topics.value[0]?.id ?? "");
});
let topicRequest = 0;
let opinionRequest = 0;
let trendRequest = 0;
const range = ref<"week" | "month" | "year">("month");
const graph = ref<GraphData | null>(null);
const trend = ref<TrendResponse | null>(null);
const opinions = ref<OpinionResponse | null>(null);
const error = ref("");

async function load(id: string) {
  if (!id) return;
  const current = ++topicRequest;
  opinionRequest++;
  trendRequest++;
  error.value = "";
  graph.value = null;
  trend.value = null;
  opinions.value = null;
  opinionError.value = "";
  opinionLoading.value = false;
  loading.value = true;
  const selectedRange = range.value;
  const results = await Promise.allSettled([fetchTopicGraph(id, 2), fetchTopicTrend(id, selectedRange)]);
  if (current !== topicRequest) return;
  if (results[0].status === "fulfilled") graph.value = results[0].value;
  if (results[1].status === "fulfilled" && range.value === selectedRange) trend.value = results[1].value;
  if (results.some((item) => item.status === "rejected")) error.value = "部分主题数据加载失败，可重新选择主题重试。";
  loading.value = false;
}

async function reloadTrend() {
  if (!topicId.value) return;
  const current = ++trendRequest;
  const id = topicId.value;
  try {
    const result = await fetchTopicTrend(id, range.value);
    if (id === topicId.value && current === trendRequest) trend.value = result;
  } catch (cause) { if (id === topicId.value && current === trendRequest) error.value = errorMessage(cause); }
}

function selectTopic(id: string) { void router.push({ path: "/explore", query: { topic: id } }); }

async function loadCatalog() {
  catalogLoading.value = true;
  try {
    const result = await fetchTopics(0, domain.value || undefined);
    topics.value = result.items;
    const current = typeof route.query.topic === "string" ? route.query.topic : "";
    if (!topics.value.some((item) => item.id === current) && topics.value[0]) {
      selectTopic(topics.value[0].id);
    }
  } catch (cause) { error.value = errorMessage(cause); }
  finally { catalogLoading.value = false; }
}

watch(domain, () => { void loadCatalog(); });
watch(topicId, (id) => { if (id) void load(id); }, { immediate: true });
onMounted(async () => {
  await loadCatalog();
});

async function compare() {
  const text = proposition.value.trim();
  if (!topicId.value || text.length < 5 || text.length > 300) {
    opinionError.value = "请选择主题，并输入 5–300 字的明确命题。";
    return;
  }
  const current = ++opinionRequest;
  opinions.value = null;
  opinionError.value = "";
  opinionLoading.value = true;
  try {
    const result = await fetchTopicOpinions(topicId.value, text);
    if (current === opinionRequest) opinions.value = result;
  } catch (cause) {
    if (current === opinionRequest) opinionError.value = errorMessage(cause);
  } finally {
    if (current === opinionRequest) opinionLoading.value = false;
  }
}
</script>

<template>
  <div class="explore-view">
    <header class="page-heading"><div><h1>让观点相遇，让原文说话。</h1><p>沿着主题发现关联，围绕一个明确命题比较证据。</p></div><AppIcon name="compass" :size="31" /></header>
    <div class="card row explore-controls">
      <label>领域 <select v-model="domain" aria-label="选择领域">
        <option value="">全部领域</option>
        <option value="technology">技术</option>
        <option value="health">健康</option>
        <option value="film">影视</option>
        <option value="literature">文学</option>
      </select></label>
      <label>主题 <select :value="topicId" aria-label="选择主题" @change="selectTopic(($event.target as HTMLSelectElement).value)">
        <option value="" disabled>选择一个已发布主题</option>
        <option v-for="topic in topics" :key="topic.id" :value="topic.id">{{ topic.name }}</option>
      </select></label>
      <select v-model="range" aria-label="趋势周期" @change="reloadTrend">
        <option value="month">月</option>
        <option value="week">周</option>
        <option value="year">年</option>
      </select>
      <button :disabled="!topicId || loading" @click="load(topicId)">刷新主题</button>
    </div>
    <p v-if="error" class="error-state" role="alert">{{ error }}</p>
    <p v-if="loading" role="status">主题加载中…</p>
    <p v-if="catalogLoading" role="status">正在加载主题目录…</p>
    <p v-else-if="!topics.length && !error" class="muted">暂无已发布主题，请先导入主题发布结果。</p>
    <div class="explore-visuals"><KnowledgeGraph v-if="graph" :data="graph" @select-topic="selectTopic" @open-source="(path) => router.push(path)" /><TrendChart v-if="trend" :data="trend" /></div>
    <p v-if="trend" class="muted">趋势按当前主题关联的节目发布日期统计。</p>
    <form class="card proposition-form" @submit.prevent="compare">
      <label for="proposition">围绕明确命题比较观点</label>
      <p class="muted">每条观点必须有原文来源；单一播客或证据不足时不强行划分正反方。</p>
      <div class="row">
        <input id="proposition" v-model="proposition" maxlength="300" placeholder="例如：类型提示可以提高 Python 项目的可维护性" style="flex: 1" />
        <button class="primary" :disabled="!topicId || opinionLoading">检索原文证据</button>
      </div>
    </form>
    <p v-if="opinionLoading" role="status">正在检索并核验引用…</p>
    <p v-if="opinionError" class="error-state" role="alert">{{ opinionError }}</p>
    <OpinionCompare v-if="opinions" :data="opinions" />
  </div>
</template>

<style scoped>
.page-heading > .app-icon { margin-bottom: 9px; color: var(--accent); }
.explore-controls { gap: 15px; padding: 17px 20px; }
.explore-controls label { display: inline-flex; gap: 12px; align-items: center; color: var(--muted); font-size: 13px; flex: 1; min-width: 0; }
.explore-controls label select { min-width: 180px; max-width: 360px; flex: 1; }
.explore-controls select { font-size: 13px; }
.explore-controls button { font-size: 13px; }
.explore-visuals { display: grid; grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr); gap: 20px; align-items: start; }
.explore-visuals > :deep(.card) { margin-bottom: 5px; }
.proposition-form { margin-top: 27px; padding: 27px; border-color: var(--accent-line); }
.proposition-form > label { font: 500 26px/1.4 var(--font-reading); color: var(--fg); }
.proposition-form .muted { font-size: 14px; line-height: 1.9; margin: 11px 0 19px; }
.proposition-form input { min-height: 47px; }
.proposition-form button { min-height: 47px; }
@media (max-width: 1100px) { .explore-visuals { grid-template-columns: 1fr; }.explore-controls label select { max-width: 100%; } }
@media (max-width: 760px) { .page-heading > .app-icon { display: none; }.explore-controls { gap: 12px; padding-inline: 16px; }.explore-controls label { flex-basis: 100%; font-size: 14px; }.explore-controls label select { min-width: 0; }.proposition-form { padding: 22px 18px; }.proposition-form > label { font-size: 24px; }.proposition-form .muted { font-size: 15px; }.proposition-form input { flex-basis: 100% !important; width: 100%; } }
</style>
