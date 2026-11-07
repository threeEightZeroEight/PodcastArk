<script setup lang="ts">
import { ref } from "vue";
import { adoptFeed, discoverPodcasts } from "../api/client";
import { errorMessage } from "../api/errors";
import type { DiscoverItem, DiscoverResponse } from "../api/types";
import AppIcon from "../components/AppIcon.vue";

const q = ref("");
const data = ref<DiscoverResponse | null>(null);
const error = ref("");
const loading = ref(false);
const busy = ref<string | null>(null);
const copyNotice = ref("");
const adopted = ref<Record<string, string>>({});

async function run() {
  const term = q.value.trim();
  if (!term) return;
  loading.value = true;
  error.value = "";
  try {
    data.value = await discoverPodcasts(term, 10);
    adopted.value = {};
  } catch (cause) {
    error.value = errorMessage(cause);
    data.value = null;
  } finally {
    loading.value = false;
  }
}

async function copy(text?: string | null) {
  if (!text) return;
  try {
    if (!navigator.clipboard) { copyNotice.value = "请手动选择并复制 RSS 地址。"; return; }
    await navigator.clipboard.writeText(text);
    copyNotice.value = "RSS 地址已复制。";
  } catch { copyNotice.value = "浏览器未允许复制，请手动选择 RSS 地址。"; }
}

async function adopt(item: DiscoverItem) {
  if (!item.rss_url) return;
  busy.value = item.rss_url;
  error.value = "";
  try {
    const res = await adoptFeed({
      rss_url: item.rss_url,
      feed_id: item.feed_id ?? undefined,
      title: item.title ?? undefined,
      authorized: true,
    });
    adopted.value[item.rss_url] =
      `已加入并抓取：新增 ${res.episodes_new} 集、任务 ${res.jobs_created}（podcast_id=${res.podcast_id}）`;
    if (data.value) {
      const hit = data.value.items.find((x) => x.rss_url === item.rss_url);
      if (hit) hit.already_in_db = true;
    }
  } catch (cause) {
    error.value = errorMessage(cause);
  } finally {
    busy.value = null;
  }
}
</script>

<template>
  <div class="discovery-view">
    <header class="page-heading"><div><h1>在资料库之外，发现新声音。</h1><p>从一个关键词出发，找到下一档感兴趣的播客。</p></div><AppIcon name="compass" :size="30" /></header>
    <form class="discovery-search" @submit.prevent="run"><AppIcon name="search" :size="21" />
      <input v-model="q" aria-label="播客关键词" placeholder="搜索播客，如 Python、AI、商业" />
      <button class="primary" type="submit" :disabled="loading">{{ loading ? "搜索中…" : "搜索" }}</button>
    </form>
    <p class="source-note">来源为 Podcast Index。加入并抓取会采集节目，并授权后台下载和处理音频。</p>
    <p v-if="error" class="error-state" role="alert">{{ error }}</p><p v-if="copyNotice" class="muted" role="status">{{ copyNotice }}</p>
    <section v-if="data"><p class="result-caption">「{{ data.query }}」找到 {{ data.count }} 个候选播客</p>
      <article v-for="(item, index) in data.items" :key="item.rss_url || index" class="card feed-result"><div class="feed-symbol"><AppIcon name="book" :size="26" /></div><div class="feed-content"><div class="feed-heading"><h2>{{ item.title || '未提供标题' }}</h2><span :class="item.already_in_db ? 'tag' : 'muted'">{{ item.already_in_db ? '已在库' : '未采集' }}</span></div><p class="rss-address">{{ item.rss_url || '暂无 RSS 地址' }}</p><div class="row"><button :disabled="!item.rss_url" @click="copy(item.rss_url)">复制 RSS</button><button class="primary" :disabled="!item.rss_url || busy === item.rss_url || (item.already_in_db && !adopted[item.rss_url || ''])" @click="adopt(item)">{{ busy === item.rss_url ? '抓取中…' : item.already_in_db ? '已在库' : '加入并抓取' }}</button></div><p v-if="item.rss_url && adopted[item.rss_url]" class="muted">{{ adopted[item.rss_url] }}</p></div></article>
      <div v-if="!data.count" class="empty-state"><h2>还没有找到这一档声音。</h2><p>试试节目名、主持人，或更简短的关键词。</p></div>
    </section>
    <section v-else-if="!error && !loading" class="discovery-empty"><AppIcon name="compass" :size="44" /><h2>下一档好节目，从一个词开始。</h2><p>找到播客后，先核对 RSS 来源，再加入资料库。</p></section>
  </div>
</template>

<style scoped>
.discovery-view { max-width: 1120px; }
.page-heading > .app-icon { color: var(--accent); margin-bottom: 9px; }
.discovery-search { display: flex; gap: 14px; align-items: center; padding: 8px 9px 8px 20px; background: var(--surface); border: 1px solid var(--line-strong); border-radius: 11px; }
.discovery-search > .app-icon { color: var(--accent); }
.discovery-search input { flex: 1; border: 0; background: transparent; padding-inline: 0; font-size: 16px; }
.discovery-search button { min-width: 83px; }
.source-note { color: var(--muted); font-size: 12px; line-height: 1.9; margin: 17px 0 25px; }
.result-caption { font-size: 13px; color: var(--muted); margin: 25px 0 19px; }
.feed-result { display: flex; gap: 22px; padding: 25px; }
.feed-symbol { background: var(--accent-soft); color: var(--accent); width: 57px; height: 57px; display: inline-flex; align-items: center; justify-content: center; border-radius: 10px; flex-shrink: 0; }
.feed-content { min-width: 0; flex: 1; }
.feed-heading { display: flex; justify-content: space-between; align-items: center; gap: 20px; }
.feed-heading h2 { font-size: 25px; margin: 0; }
.feed-heading > span { font-size: 12px; flex-shrink: 0; }
.rss-address { font: 12px/1.8 ui-monospace, monospace; color: var(--muted); overflow-wrap: anywhere; margin: 11px 0 17px; }
.feed-content > .muted { margin-top: 15px; margin-bottom: 0; }
.discovery-empty { padding: 65px 25px; text-align: center; color: var(--muted); }
.discovery-empty h2 { margin-top: 27px; color: var(--fg); font-size: 28px; }
.discovery-empty p { font-size: 14px; }
@media (max-width: 760px) { .page-heading > .app-icon { display: none; }.discovery-search { padding-left: 14px; gap: 10px; }.discovery-search input { font-size: 16px; }.discovery-search button { min-width: 66px; padding-inline: 14px; }.feed-result { gap: 13px; padding: 20px 17px; }.feed-symbol { width: 41px; height: 41px; }.feed-heading { display: block; }.feed-heading h2 { font-size: 22px; margin-bottom: 11px; }.discovery-empty { padding-inline: 0; }.discovery-empty p { font-size: 16px; } }
</style>
