<script setup lang="ts">
import { ref } from "vue";
import { useRouter } from "vue-router";
import SearchBar from "../components/SearchBar.vue";
import SegmentCard from "../components/SegmentCard.vue";
import { search } from "../api/client";
import type { SearchResponse } from "../api/types";

const router = useRouter();
const result = ref<SearchResponse | null>(null);
const error = ref("");
const groupByEpisode = ref(false);
const loading = ref(false);

async function run(payload: { q: string; mode: "keyword" | "semantic" | "hybrid" }) {
  loading.value = true;
  error.value = "";
  try {
    result.value = await search({
      q: payload.q,
      mode: payload.mode,
      top_k: 20,
      group_by: groupByEpisode.value ? "episode" : "none",
    });
  } catch (exc: any) {
    error.value = exc?.response?.data?.detail || String(exc?.message || exc);
    result.value = null;
  } finally {
    loading.value = false;
  }
}

function openEpisode(episodeId: string) {
  router.push(`/episode/${episodeId}`);
}
</script>

<template>
  <div>
    <h2>搜索</h2>
    <SearchBar @search="run" />
    <label class="row muted" style="margin-bottom: 10px">
      <input v-model="groupByEpisode" type="checkbox" @change="() => result && run({ q: result.query, mode: result.mode })" />
      按单集聚合
    </label>
    <p v-if="loading" class="muted">检索中…</p>
    <p v-if="error" class="skip">{{ error }}</p>
    <template v-if="result">
      <p class="muted">
        mode={{ result.mode }} · total={{ result.total }} · took={{ result.took_ms }}ms
      </p>
      <template v-if="result.groups && result.groups.length">
        <div v-for="group in result.groups" :key="group.episode_id" class="card">
          <div class="row" style="justify-content: space-between">
            <strong style="cursor: pointer" @click="openEpisode(group.episode_id)">
              {{ group.episode_title }}
            </strong>
            <span class="muted">{{ group.hit_count }} 段命中 · max={{ group.max_score.toFixed(3) }}</span>
          </div>
          <SegmentCard v-for="hit in group.hits || []" :key="hit.segment_id" :hit="hit" @open-episode="openEpisode" />
        </div>
      </template>
      <template v-else>
        <SegmentCard v-for="hit in result.items" :key="hit.segment_id" :hit="hit" @open-episode="openEpisode" />
      </template>
      <p v-if="result.total === 0" class="muted">无结果。</p>
    </template>
  </div>
</template>