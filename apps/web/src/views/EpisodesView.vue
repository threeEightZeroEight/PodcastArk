<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { fetchEpisodes } from "../api/client";
import type { EpisodeListResponse } from "../api/types";

const router = useRouter();
const data = ref<EpisodeListResponse | null>(null);
const error = ref("");
const status = ref("");
const page = ref(1);
const pageSize = 60;

const totalPages = computed(() => (data.value ? Math.max(1, Math.ceil(data.value.total / pageSize)) : 1));

async function load() {
  error.value = "";
  try {
    data.value = await fetchEpisodes({
      status: status.value || undefined,
      limit: pageSize,
      offset: (page.value - 1) * pageSize,
    });
  } catch (exc: any) {
    error.value = exc?.response?.data?.detail || String(exc?.message || exc);
  }
}

function go(next: number) {
  if (next < 1 || next > totalPages.value) return;
  page.value = next;
  load();
}

onMounted(load);
</script>

<template>
  <div>
    <h2>全部单集</h2>
    <div class="card row">
      <span class="muted">状态过滤</span>
      <select v-model="status" @change="() => { page = 1; load(); }">
        <option value="">全部</option>
        <option value="INDEXED">已索引 INDEXED</option>
        <option value="TRANSCRIBING">转写中</option>
        <option value="QUEUED">排队</option>
        <option value="FAILED">失败</option>
      </select>
      <span class="muted" v-if="data">共 {{ data.total }} 集（第 {{ page }}/{{ totalPages }} 页）</span>
    </div>
    <p v-if="error" class="skip">{{ error }}</p>
    <div v-if="data" class="card">
      <table>
        <thead>
          <tr>
            <th>标题</th>
            <th>状态</th>
            <th>时长(min)</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="ep in data.items" :key="ep.id" style="cursor: pointer" @click="router.push(`/episode/${ep.id}`)">
            <td>{{ ep.title }}</td>
            <td :class="{ skip: ep.status === 'FAILED' }">{{ ep.status }}</td>
            <td>{{ ep.duration_sec ? Math.round(ep.duration_sec / 60) : "-" }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="row" v-if="data">
      <button :disabled="page <= 1" @click="go(page - 1)">上一页</button>
      <button :disabled="page >= totalPages" @click="go(page + 1)">下一页</button>
    </div>
  </div>
</template>