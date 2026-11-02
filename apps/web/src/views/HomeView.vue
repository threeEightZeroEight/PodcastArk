<script setup lang="ts">
import { onMounted, ref } from "vue";
import RecommendationSection from "../components/RecommendationSection.vue";
import { fetchRecommendations } from "../api/client";
import type { RecommendationResponse } from "../api/types";

const data = ref<RecommendationResponse | null>(null);
const error = ref("");

onMounted(async () => {
  try {
    data.value = await fetchRecommendations();
  } catch (exc: any) {
    error.value = String(exc?.message || exc);
  }
});
</script>

<template>
  <div>
    <h2>首页 · 智能发现</h2>
    <p v-if="error" class="skip">加载失败：{{ error }}</p>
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