<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import EpisodeTile from "../components/EpisodeTile.vue";
import AppIcon from "../components/AppIcon.vue";
import { fetchEpisodes } from "../api/client";
import { errorMessage } from "../api/errors";
import type { EpisodeListItem, EpisodeListResponse } from "../api/types";

const data = ref<EpisodeListResponse | null>(null);
const error = ref("");
const loading = ref(false);
const status = ref("");
const category = ref("");
const page = ref(1);
const pageSize = 60;
let request = 0;

const totalPages = computed(() => (data.value ? Math.max(1, Math.ceil(data.value.total / pageSize)) : 1));

async function load() {
  const current = ++request;
  error.value = "";
  loading.value = true;
  try {
    const result = await fetchEpisodes({
      status: status.value || undefined,
      category: category.value || undefined,
      limit: pageSize,
      offset: (page.value - 1) * pageSize,
    });
    if (current === request) data.value = result;
  } catch (cause) { if (current === request) error.value = errorMessage(cause); }
  finally { if (current === request) loading.value = false; }
}

function go(next: number) {
  if (next < 1 || next > totalPages.value) return;
  page.value = next;
  load();
}

onMounted(load);

function statusLabel(status: string) {
  switch (status) {
    case "INDEXED": return "原文已就绪";
    case "TRANSCRIBING": return "转写中";
    case "QUEUED": return "排队中";
    case "FAILED": return "处理未完成";
    default: return status;
  }
}
function caption(episode: EpisodeListItem) {
  const domain = categoryLabel(episode.category || "");
  return [domain, episode.published_at?.slice(0, 10), statusLabel(episode.status)].filter(Boolean).join(" / ");
}
function categoryLabel(value: string) {
  switch (value) {
    case "health": return "健康";
    case "film": return "影视";
    case "literature": return "文学";
    case "technology": return "技术";
    default: return "";
  }
}
</script>

<template>
  <div class="catalog-view">
    <header class="page-heading"><div><h1>给下一次聆听，留个位置。</h1><p>浏览完整单集，回到每一段声音的出处。</p></div><AppIcon name="library" :size="30" /></header>
    <div class="catalog-controls">
      <label>领域<select v-model="category" aria-label="领域" @change="() => { page = 1; load(); }">
        <option value="">全部领域</option>
        <option value="health">健康</option>
        <option value="film">影视</option>
        <option value="literature">文学</option>
        <option value="technology">技术</option>
      </select></label>
      <label>节目状态<select v-model="status" aria-label="节目状态" @change="() => { page = 1; load(); }">
        <option value="">全部</option>
        <option value="INDEXED">已索引 INDEXED</option>
        <option value="TRANSCRIBING">转写中</option>
        <option value="QUEUED">排队</option>
        <option value="FAILED">失败</option>
      </select></label>
      <span v-if="data">共 {{ data.total }} 集，当前第 {{ page }} / {{ totalPages }} 页</span>
    </div>
    <p v-if="error" class="error-state" role="alert">{{ error }}</p>
    <p v-if="loading" class="loading-state" role="status">正在整理节目资料库…</p>
    <div v-if="data" class="catalog-grid" :aria-busy="loading">
      <EpisodeTile v-for="episode in data.items" :key="episode.id" :episode-id="episode.id" :title="episode.title" :caption="caption(episode)" :reason="episode.duration_sec ? `${Math.round(episode.duration_sec / 60)} 分钟` : undefined" />
    </div>
    <div v-if="data && !data.items.length && !loading" class="empty-state"><h2>这里还没有单集。</h2><p>可以切换节目状态，查看其他内容。</p></div>
    <nav class="row pagination" v-if="data" aria-label="单集分页">
      <button :disabled="loading || page <= 1" @click="go(page - 1)">上一页</button><span>第 {{ page }} / {{ totalPages }} 页</span><button :disabled="loading || page >= totalPages" @click="go(page + 1)">下一页</button>
    </nav>
    <div class="catalog-footer">
      <AppIcon name="book" :size="16" /><span>原文尚未就绪的节目，也可以先浏览标题与音频。</span>
    </div>
  </div>
</template>

<style scoped>
.page-heading > .app-icon { color: var(--accent); margin-bottom: 8px; }
.catalog-controls { display: flex; align-items: center; justify-content: space-between; gap: 20px; padding-bottom: 23px; margin-bottom: 28px; border-bottom: 1px solid var(--line); }
.catalog-controls label { display: flex; align-items: center; gap: 14px; font-size: 13px; color: var(--muted); }
.catalog-controls select { min-width: 180px; font-size: 13px; }
.catalog-controls > span { color: var(--muted); font-size: 12px; }
.catalog-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 33px 23px; }
.catalog-grid[aria-busy="true"] { opacity: .5; pointer-events: none; }
.pagination { padding-top: 20px; border-top: 1px solid var(--line); font-size: 13px; color: var(--muted); }
.catalog-footer { display: flex; align-items: center; gap: 9px; margin-top: 29px; font-size: 12px; color: var(--muted); }
@media (max-width: 1150px) { .catalog-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
@media (max-width: 760px) { .page-heading > .app-icon { display: none; }.catalog-controls { align-items: start; flex-direction: column; gap: 14px; }.catalog-controls label { width: 100%; justify-content: space-between; }.catalog-controls select { min-width: 0; width: 200px; }.catalog-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 27px 15px; }.catalog-footer { line-height: 1.9; align-items: start; }.catalog-footer .app-icon { margin-top: 4px; } }
</style>
