<script setup lang="ts">
import { onMounted, ref } from "vue";
import MetricChart from "../components/MetricChart.vue";
import JobStatusBoard from "../components/JobStatusBoard.vue";
import { fetchAdminJobs, fetchAdminStats } from "../api/client";
import type { AdminStats, JobListResponse } from "../api/types";

const stats = ref<AdminStats | null>(null);
const jobs = ref<JobListResponse | null>(null);
const statusFilter = ref("");
const error = ref("");

async function loadJobs() {
  jobs.value = await fetchAdminJobs({ status: statusFilter.value || undefined, page: 1 });
}

onMounted(async () => {
  try {
    stats.value = await fetchAdminStats();
    await loadJobs();
  } catch (exc: any) {
    error.value = exc?.response?.data?.detail || String(exc?.message || exc);
  }
});
</script>

<template>
  <div>
    <h2>数据中心</h2>
    <p v-if="error" class="skip">{{ error }}</p>
    <template v-if="stats">
      <div class="grid" style="margin-bottom: 12px">
        <div class="card"><div class="muted">节目</div><h3>{{ stats.podcasts }}</h3></div>
        <div class="card"><div class="muted">单集</div><h3>{{ stats.episodes }}</h3></div>
        <div class="card"><div class="muted">片段</div><h3>{{ stats.segments }}</h3></div>
        <div class="card"><div class="muted">已索引片段</div><h3>{{ stats.indexed_segments }}</h3></div>
        <div class="card"><div class="muted">音频时长(h)</div><h3>{{ stats.audio_hours }}</h3></div>
        <div class="card"><div class="muted">元数据索引延迟(s)</div><h3>{{ stats.metadata_index_delay_sec }}</h3></div>
        <div class="card"><div class="muted">全文索引延迟(s)</div><h3>{{ stats.full_index_delay_sec }}</h3></div>
        <div class="card"><div class="muted">检索 P95(ms)</div><h3>{{ stats.search_latency_p95_ms }}</h3></div>
      </div>
      <MetricChart :stats="stats" />
    </template>
    <div class="card row">
      <span class="muted">任务状态过滤</span>
      <select v-model="statusFilter" @change="loadJobs">
        <option value="">全部</option>
        <option value="PENDING">PENDING</option>
        <option value="RUNNING">RUNNING</option>
        <option value="SUCCESS">SUCCESS</option>
        <option value="FAILED">FAILED</option>
        <option value="RETRYING">RETRYING</option>
      </select>
    </div>
    <JobStatusBoard v-if="jobs" :items="jobs.items" :total="jobs.total" />
  </div>
</template>