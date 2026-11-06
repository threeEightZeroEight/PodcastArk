<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import SearchBar from "../components/SearchBar.vue";
import SegmentCard from "../components/SegmentCard.vue";
import { fetchPodcasts, fetchTopics, search, searchEpisodes } from "../api/client";
import { errorMessage } from "../api/errors";
import type { SearchResponse, TopicRef } from "../api/types";
import type { EpisodeMetadataSearchResponse } from "../../../../packages/contracts/types";

const router = useRouter();
const route = useRoute();
const result = ref<SearchResponse | null>(null);
const episodes = ref<EpisodeMetadataSearchResponse | null>(null);
const currentPage = computed(() => result.value || episodes.value);
const error = ref("");
const catalogError = ref("");
const loading = ref(false);
const q = ref("");
const mode = ref<"keyword" | "semantic" | "hybrid">("hybrid");
const scope = ref("segments");
const podcast = ref("");
const topic = ref("");
const dateFrom = ref("");
const dateTo = ref("");
const grouped = ref(false);
const podcasts = ref<TopicRef[]>([]);
const topics = ref<TopicRef[]>([]);
let request = 0;

function text(value: unknown): string { return typeof value === "string" ? value : ""; }

function navigate(page = 1, query = q.value, nextMode = mode.value) {
  if (!query.trim()) return;
  if (dateFrom.value && dateTo.value && dateFrom.value > dateTo.value) {
    error.value = "开始日期不得晚于结束日期。";
    return;
  }
  void router.push({ path: "/search", query: {
    q: query.trim(), mode: nextMode, page: String(page), scope: scope.value,
    ...(podcast.value ? { podcast: podcast.value } : {}),
    ...(topic.value && scope.value === "segments" ? { topic: topic.value } : {}),
    ...(dateFrom.value ? { from: dateFrom.value } : {}),
    ...(dateTo.value ? { to: dateTo.value } : {}),
    ...(grouped.value ? { group: "episode" } : {}),
  } });
}

watch(() => route.query, async (query) => {
  const current = ++request;
  q.value = text(query.q);
  mode.value = ["keyword", "semantic"].includes(text(query.mode)) ? text(query.mode) as "keyword" | "semantic" : "hybrid";
  scope.value = query.scope === "metadata" ? "metadata" : "segments";
  podcast.value = text(query.podcast);
  topic.value = text(query.topic);
  dateFrom.value = text(query.from);
  dateTo.value = text(query.to);
  grouped.value = query.group === "episode";
  result.value = null;
  episodes.value = null;
  error.value = "";
  loading.value = false;
  if (!q.value.trim()) return;
  const page = Math.max(1, Math.floor(Number(query.page)) || 1);
  loading.value = true;
  const common = { q: q.value, page, podcast_id: podcast.value || undefined,
    date_from: dateFrom.value || undefined, date_to: dateTo.value || undefined };
  try {
    if (scope.value === "metadata") {
      const response = await searchEpisodes({ ...common, page_size: 20 });
      if (current === request) episodes.value = response;
    } else {
      const response = await search({ ...common, mode: mode.value, top_k: 20,
        topic_ids: topic.value ? [topic.value] : undefined, group_by: grouped.value ? "episode" : "none" });
      if (current === request) result.value = response;
    }
  } catch (cause) {
    if (current === request) error.value = errorMessage(cause);
  } finally {
    if (current === request) loading.value = false;
  }
}, { immediate: true });

onMounted(async () => {
  const results = await Promise.allSettled([fetchPodcasts(), fetchTopics()]);
  if (results[0].status === "fulfilled") podcasts.value = results[0].value.items;
  if (results[1].status === "fulfilled") topics.value = results[1].value.items;
  if (results.some((item) => item.status === "rejected")) catalogError.value = "筛选目录暂时不可用，仍可直接搜索。";
});

function openEpisode(episodeId: string) {
  router.push(`/episode/${encodeURIComponent(episodeId)}`);
}
</script>

<template>
  <div>
    <h2>搜索</h2>
    <SearchBar :query="q" :mode="mode" :metadata="scope === 'metadata'" @search="({ q, mode }) => navigate(1, q, mode)" />
    <form class="card row" aria-label="搜索筛选" @submit.prevent="navigate()">
      <label>搜索范围 <select v-model="scope" aria-label="搜索范围">
        <option value="segments">转写片段</option><option value="metadata">节目标题与简介</option>
      </select></label>
      <label>播客 <select v-model="podcast" aria-label="播客筛选"><option value="">全部播客</option>
        <option v-for="item in podcasts" :key="item.id" :value="item.id">{{ item.name }}</option></select></label>
      <label v-if="scope === 'segments'">主题 <select v-model="topic" aria-label="主题筛选"><option value="">全部主题</option>
        <option v-for="item in topics" :key="item.id" :value="item.id">{{ item.name }}</option></select></label>
      <label>开始日期 <input v-model="dateFrom" type="date" aria-label="开始日期" /></label>
      <label>结束日期 <input v-model="dateTo" type="date" aria-label="结束日期" /></label>
      <label v-if="scope === 'segments'"><input v-model="grouped" type="checkbox" /> 按单集聚合</label>
      <button :disabled="loading || !q.trim()">应用筛选</button>
    </form>
    <p v-if="catalogError" class="muted">{{ catalogError }}</p>
    <p v-if="loading" class="muted" role="status">检索中…</p>
    <div v-if="error" class="skip" role="alert"><p>{{ error }}</p>
      <button v-if="scope === 'segments' && mode !== 'keyword'" @click="navigate(1, q, 'keyword')">改用关键词检索</button>
    </div>
    <template v-if="result">
      <p class="muted">
        {{ result.total_is_exact ? '共' : '候选窗口内共' }} {{ result.total }} 个片段 · 检索执行 {{ result.took_ms }} ms
      </p>
      <p v-if="!result.total_is_exact" class="muted">最多浏览前 {{ result.result_window }} 条候选，可用筛选缩小范围。</p>
      <template v-if="result.groups && result.groups.length">
        <div v-for="group in result.groups" :key="group.episode_id" class="card">
          <div class="row" style="justify-content: space-between">
            <strong style="cursor: pointer" @click="openEpisode(group.episode_id)">
              {{ group.episode_title }}
            </strong>
            <span class="muted">{{ group.hit_count }} 段命中 · max={{ group.max_score.toFixed(3) }}</span>
          </div>
          <SegmentCard v-for="hit in group.hits || [group.best_hit]" :key="hit.segment_id" :hit="hit" @open-episode="openEpisode" />
        </div>
      </template>
      <template v-else>
        <SegmentCard v-for="hit in result.items" :key="hit.segment_id" :hit="hit" @open-episode="openEpisode" />
      </template>
    </template>
    <template v-if="episodes">
      <p class="muted">共 {{ episodes.total }} 个节目。标题和简介可以先于转写内容被检索。</p>
      <article v-for="item in episodes.items" :key="item.episode_id" class="card">
        <RouterLink :to="item.jump_url"><strong>{{ item.title }}</strong></RouterLink>
        <p>{{ item.description }}</p><p class="muted">{{ item.published_at?.slice(0, 10) }}</p>
      </article>
    </template>
    <template v-if="currentPage">
      <p v-if="!currentPage.total" class="muted">没有找到匹配结果。</p>
      <nav class="card row" aria-label="搜索分页">
        <button :disabled="loading || currentPage.page <= 1" @click="navigate(currentPage.page - 1)">上一页</button>
        <span>第 {{ currentPage.page }} 页</span>
        <button :disabled="loading || !currentPage.has_next" @click="navigate(currentPage.page + 1)">下一页</button>
      </nav>
    </template>
  </div>
</template>
