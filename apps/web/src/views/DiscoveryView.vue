<script setup lang="ts">
import { ref } from "vue";
import { adoptFeed, discoverPodcasts } from "../api/client";
import type { DiscoverResponse } from "../api/types";

const q = ref("");
const data = ref<DiscoverResponse | null>(null);
const error = ref("");
const loading = ref(false);
const busy = ref<string | null>(null);
const adopted = ref<Record<string, string>>({});

async function run() {
  const term = q.value.trim();
  if (!term) return;
  loading.value = true;
  error.value = "";
  try {
    data.value = await discoverPodcasts(term, 10);
    adopted.value = {};
  } catch (exc: any) {
    error.value = exc?.response?.data?.detail || String(exc?.message || exc);
    data.value = null;
  } finally {
    loading.value = false;
  }
}

function copy(text?: string | null) {
  if (text) navigator.clipboard?.writeText(text);
}

async function adopt(item: any) {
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
  } catch (exc: any) {
    error.value = exc?.response?.data?.detail || String(exc?.message || exc);
  } finally {
    busy.value = null;
  }
}
</script>

<template>
  <div>
    <h2>发现播客（Podcast Index）</h2>
    <p class="muted">
      搜关键词 → 候选 RSS。「加入并抓取」会把该播客**立即采集入库并授权**，随后后台自动下载/转写/分析/索引。
    </p>
    <div class="card row">
      <input v-model="q" placeholder="关键词，如 python / AI / 商业" style="flex: 1" @keyup.enter="run" />
      <button class="primary" :disabled="loading" @click="run">{{ loading ? "搜索中…" : "搜索" }}</button>
    </div>
    <p v-if="error" class="skip">{{ error }}</p>
    <div v-if="data" class="card">
      <p class="muted">查询「{{ data.query }}」→ {{ data.count }} 个候选</p>
      <table>
        <thead>
          <tr><th>标题</th><th>RSS</th><th>状态</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-for="(item, i) in data.items" :key="i">
            <td>{{ item.title || "(无标题)" }}</td>
            <td class="muted" style="max-width: 260px; word-break: break-all">{{ item.rss_url }}</td>
            <td>
              <span v-if="item.already_in_db" class="tag">已在库</span>
              <span v-else class="skip">未采集</span>
            </td>
            <td>
              <div class="row">
                <button @click="copy(item.rss_url)">复制</button>
                <button
                  class="primary"
                  :disabled="busy === item.rss_url || (item.already_in_db && !adopted[item.rss_url || ''])"
                  @click="adopt(item)"
                >
                  {{ busy === item.rss_url ? "抓取中…" : item.already_in_db ? "已在库" : "加入并抓取" }}
                </button>
              </div>
              <p v-if="item.rss_url && adopted[item.rss_url]" class="muted">{{ adopted[item.rss_url] }}</p>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-if="data.count === 0" class="muted">无结果。</p>
    </div>
  </div>
</template>