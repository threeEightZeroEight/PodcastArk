<script setup lang="ts">
import { ref } from "vue";
import { discoverPodcasts } from "../api/client";
import type { DiscoverResponse } from "../api/types";

const q = ref("");
const data = ref<DiscoverResponse | null>(null);
const error = ref("");
const loading = ref(false);

async function run() {
  const term = q.value.trim();
  if (!term) return;
  loading.value = true;
  error.value = "";
  try {
    data.value = await discoverPodcasts(term, 10);
  } catch (exc: any) {
    error.value = exc?.response?.data?.detail || String(exc?.message || exc);
    data.value = null;
  } finally {
    loading.value = false;
  }
}

function copy(text?: string | null) {
  if (!text) return;
  navigator.clipboard?.writeText(text);
}
</script>

<template>
  <div>
    <h2>发现播客（Podcast Index）</h2>
    <p class="muted">
      按关键词搜索播客目录，得到候选 RSS；「已在库」表示该 RSS 已采集过。把 RSS 加入采集源即可抓取。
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
          <tr><th>标题</th><th>RSS</th><th>状态</th><th></th></tr>
        </thead>
        <tbody>
          <tr v-for="(item, i) in data.items" :key="i">
            <td>{{ item.title || "(无标题)" }}</td>
            <td class="muted" style="max-width: 320px; word-break: break-all">{{ item.rss_url }}</td>
            <td>
              <span v-if="item.already_in_db" class="tag">已在库</span>
              <span v-else class="skip">未采集</span>
            </td>
            <td>
              <button @click="copy(item.rss_url)">复制 RSS</button>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-if="data.count === 0" class="muted">无结果。</p>
    </div>
  </div>
</template>