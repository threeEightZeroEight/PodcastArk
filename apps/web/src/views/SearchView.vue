<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import SearchBar from "../components/SearchBar.vue";
import SegmentCard from "../components/SegmentCard.vue";
import AppIcon from "../components/AppIcon.vue";
import { fetchPodcasts, fetchTopics, search, searchEpisodes } from "../api/client";
import { errorMessage } from "../api/errors";
import type { SearchResponse, TopicRef, EpisodeMetadataSearchResponse } from "../api/types";
import { useActivityStore } from "../stores/activity";

const router = useRouter();
const route = useRoute();
const activity = useActivityStore();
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
  const queryMode = text(query.mode);
  mode.value = queryMode === "keyword" || queryMode === "semantic" ? queryMode : "hybrid";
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
    if (current === request && page === 1) {
      activity.record({ kind: "search", query: common.q.trim() });
    }
  } catch (cause) {
    if (current === request) error.value = errorMessage(cause);
  } finally {
    if (current === request) loading.value = false;
  }
}, { immediate: true });

onBeforeUnmount(() => { request++; });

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
  <div class="search-view">
    <header class="page-heading"><div><h1>搜索声音里的答案。</h1><p>找一集节目，也找一句值得回听的话。</p></div><AppIcon name="search" :size="30" /></header>
    <SearchBar :query="q" :mode="mode" :metadata="scope === 'metadata'" @search="({ q, mode }) => navigate(1, q, mode)" />
    <details class="filter-panel"><summary><AppIcon name="filter" :size="17" />筛选条件<span>{{ scope === 'metadata' ? '标题与简介' : '声音片段' }}{{ podcast ? ' / 已选播客' : '' }}{{ dateFrom || dateTo ? ' / 日期范围' : '' }}</span></summary>
    <form class="search-filters" aria-label="搜索筛选" @submit.prevent="navigate()">
      <label>搜索范围 <select v-model="scope" aria-label="搜索范围">
        <option value="segments">转写片段</option><option value="metadata">节目标题与简介</option>
      </select></label>
      <label>播客 <select v-model="podcast" aria-label="播客筛选"><option value="">全部播客</option>
        <option v-for="item in podcasts" :key="item.id" :value="item.id">{{ item.name }}</option></select></label>
      <label v-if="scope === 'segments'">主题 <select v-model="topic" aria-label="主题筛选"><option value="">全部主题</option>
        <option v-for="item in topics" :key="item.id" :value="item.id">{{ item.name }}</option></select></label>
      <label>开始日期 <input v-model="dateFrom" type="date" aria-label="开始日期" /></label>
      <label>结束日期 <input v-model="dateTo" type="date" aria-label="结束日期" /></label>
      <div class="filter-actions"><label v-if="scope === 'segments'" class="grouping-toggle"><input v-model="grouped" type="checkbox" /> 按单集聚合</label><button class="primary" :disabled="loading || !q.trim()">应用筛选</button></div>
    </form>
    </details>
    <p v-if="catalogError" class="muted">{{ catalogError }}</p>
    <p v-if="loading" class="loading-state" role="status">正在寻找相关原文…</p>
    <div v-if="error" class="error-state" role="alert"><p>{{ error }}</p>
      <button v-if="scope === 'segments' && mode !== 'keyword'" @click="navigate(1, q, 'keyword')">改用关键词检索</button>
    </div>
    <template v-if="result">
      <div class="result-summary"><span>{{ result.total_is_exact ? '找到' : '当前可浏览' }} {{ result.total }} 个片段</span><span>检索耗时 {{ result.took_ms }} ms</span></div>
      <p v-if="!result.total_is_exact" class="muted">最多浏览前 {{ result.result_window }} 条候选，可用筛选缩小范围。</p>
      <template v-if="result.groups && result.groups.length">
        <div v-for="group in result.groups" :key="group.episode_id" class="card">
          <div class="row" style="justify-content: space-between">
            <button class="group-title" @click="openEpisode(group.episode_id)">
              {{ group.episode_title }}
            </button>
            <span class="muted">{{ group.hit_count }} 段相关原文</span>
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
      <article v-for="item in episodes.items" :key="item.episode_id" class="card metadata-result">
        <h2><RouterLink :to="item.jump_url">{{ item.title }}</RouterLink></h2>
        <p>{{ item.description }}</p><p class="muted">{{ item.published_at?.slice(0, 10) }}</p>
      </article>
    </template>
    <template v-if="currentPage">
      <p v-if="!currentPage.total" class="muted">没有找到匹配结果。</p>
      <nav class="row pagination" aria-label="搜索分页">
        <button :disabled="loading || currentPage.page <= 1" @click="navigate(currentPage.page - 1)">上一页</button>
        <span>第 {{ currentPage.page }} 页</span>
        <button :disabled="loading || !currentPage.has_next" @click="navigate(currentPage.page + 1)">下一页</button>
      </nav>
    </template>
    <section v-if="!q.trim() && !loading" class="search-start"><AppIcon name="book" :size="30" /><h2>你想听懂什么？</h2><p>试着输入一个概念、一段记忆，或你正在思考的问题。</p><div class="row"><button @click="navigate(1, 'Python memory management', 'hybrid')">Python 内存管理</button><button @click="navigate(1, 'AI in open source', 'hybrid')">AI 与开源</button></div></section>
  </div>
</template>

<style scoped>
.search-view { max-width: 1120px; }
.page-heading > .app-icon { color: var(--accent); margin-bottom: 8px; }
.filter-panel { border: 1px solid var(--line); border-radius: 10px; background: var(--surface-soft); margin-bottom: 26px; }
.filter-panel > summary { display: flex; align-items: center; gap: 10px; padding: 8px 18px; min-height: 49px; font-size: 13px; cursor: pointer; list-style: none; color: var(--fg); }
.filter-panel > summary span { margin-left: auto; font-size: 12px; color: var(--muted); }
.filter-panel[open] > summary { border-bottom: 1px solid var(--line); }
.search-filters { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 17px 14px; padding: 20px; }
.search-filters > label { display: grid; gap: 7px; min-width: 0; font-size: 12px; color: var(--muted); }
.search-filters select, .search-filters input[type="date"] { width: 100%; font-size: 13px; padding-inline: 10px; }
.filter-actions { grid-column: 1 / -1; display: flex; justify-content: space-between; align-items: center; gap: 15px; }
.grouping-toggle { display: flex; align-items: center; gap: 9px; min-height: 44px; font-size: 13px; color: var(--muted); }
.result-summary { display: flex; gap: 18px; justify-content: space-between; margin: 26px 0 19px; color: var(--muted); font-size: 13px; }
.result-summary > span:last-child { color: var(--muted); font-size: 12px; }
.group-title { font: 500 22px/1.5 var(--font-reading); border: 0; background: transparent; text-align: left; padding-inline: 0; }
.metadata-result h2 { font-size: 25px; }
.metadata-result p { line-height: 1.9; }
.pagination > span { color: var(--muted); font-size: 13px; }
.search-start { padding: 58px 28px 44px; text-align: center; color: var(--muted); }
.search-start h2 { margin: 18px 0 11px; font-size: 29px; color: var(--fg); }
.search-start p { font-size: 14px; }
.search-start .row { justify-content: center; margin-top: 23px; }
.search-start button { border-radius: 23px; padding-inline: 19px; }
@media (max-width: 1150px) { .search-filters { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
@media (max-width: 760px) { .page-heading > .app-icon { display: none; }.search-filters { grid-template-columns: repeat(2, minmax(0, 1fr)); padding: 17px 13px; gap: 16px 10px; }.search-filters > label { font-size: 12px; }.search-filters select, .search-filters input[type="date"] { font-size: 13px; padding-inline: 7px; }.filter-panel > summary { padding-inline: 14px; font-size: 13px; }.filter-panel > summary span { font-size: 12px; max-width: 150px; text-align: right; }.result-summary { font-size: 12px; }.metadata-result h2 { font-size: 23px; }.search-start { padding: 36px 0 25px; }.search-start p { font-size: 16px; } }
</style>
