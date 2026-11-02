<script setup lang="ts">
import { ref } from "vue";
import KnowledgeGraph from "../components/KnowledgeGraph.vue";
import TrendChart from "../components/TrendChart.vue";
import OpinionCompare from "../components/OpinionCompare.vue";
import { fetchTopicGraph, fetchTopicOpinions, fetchTopicTrend } from "../api/client";
import type { GraphData, OpinionResponse, TrendResponse } from "../api/types";

const topicId = ref("");
const range = ref<"week" | "month" | "year">("month");
const graph = ref<GraphData | null>(null);
const trend = ref<TrendResponse | null>(null);
const opinions = ref<OpinionResponse | null>(null);
const error = ref("");

async function load(id: string) {
  if (!id) return;
  error.value = "";
  try {
    graph.value = await fetchTopicGraph(id, 2);
    trend.value = await fetchTopicTrend(id, range.value);
    opinions.value = await fetchTopicOpinions(id);
  } catch (exc: any) {
    error.value = exc?.response?.data?.detail || String(exc?.message || exc);
  }
}

async function reloadTrend() {
  if (topicId.value) trend.value = await fetchTopicTrend(topicId.value, range.value);
}
</script>

<template>
  <div>
    <h2>知识探索</h2>
    <div class="card row">
      <input v-model="topicId" placeholder="输入 topic_id（如 2d49c22ae1f0e22a）" style="flex: 1" />
      <select v-model="range" @change="reloadTrend">
        <option value="month">月</option>
        <option value="week">周</option>
        <option value="year">年</option>
      </select>
      <button class="primary" @click="load(topicId.trim())">加载</button>
    </div>
    <p v-if="error" class="skip">{{ error }}</p>
    <KnowledgeGraph v-if="graph" :data="graph" @select-topic="(id) => { topicId = id; load(id); }" />
    <TrendChart v-if="trend" :data="trend" />
    <OpinionCompare v-if="opinions" :data="opinions" />
  </div>
</template>