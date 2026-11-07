<script setup lang="ts">
import { onMounted, ref } from "vue";
import MetricChart from "../components/MetricChart.vue";
import JobStatusBoard from "../components/JobStatusBoard.vue";
import AppIcon from "../components/AppIcon.vue";
import { fetchAdminJobs, fetchAdminStats, fetchExperimentSearch } from "../api/client";
import { errorMessage } from "../api/errors";
import type { AdminStats, JobListResponse, ExperimentSearchResponse } from "../api/types";

const stats = ref<AdminStats | null>(null);
const jobs = ref<JobListResponse | null>(null);
const statusFilter = ref("");
const error = ref("");
const jobError = ref("");
const experiment = ref<ExperimentSearchResponse | null>(null);
const loading = ref(false);
const jobsLoading = ref(false);
let jobRequest = 0;

async function loadJobs(page = 1) {
  const current = ++jobRequest;
  jobsLoading.value = true;
  jobError.value = "";
  try {
    const result = await fetchAdminJobs({ status: statusFilter.value || undefined, page });
    if (current === jobRequest) jobs.value = result;
  } catch (cause) {
    if (current === jobRequest) jobError.value = errorMessage(cause);
  } finally { if (current === jobRequest) jobsLoading.value = false; }
}

async function refresh() {
  loading.value = true;
  error.value = "";
  const result = await Promise.allSettled([fetchAdminStats(), fetchExperimentSearch(), loadJobs(jobs.value?.page || 1)]);
  if (result[0].status === "fulfilled") stats.value = result[0].value;
  else error.value = errorMessage(result[0].reason);
  if (result[1].status === "fulfilled") experiment.value = "experiment_id" in result[1].value
    ? result[1].value as ExperimentSearchResponse : null;
  else error.value = [error.value, "实验结果暂时不可用。"].filter(Boolean).join(" ");
  loading.value = false;
}
onMounted(refresh);
</script>

<template>
  <div class="admin-view">
    <header class="page-heading"><div><h1>数据中心</h1><p>节目索引、处理任务与检索实验的真实状态。</p></div><button class="refresh-button" :disabled="loading" @click="refresh"><AppIcon name="back" :size="17" />{{ loading ? '刷新中…' : '刷新数据' }}</button></header>
    <p v-if="error" class="error-state" role="alert">{{ error }}</p>
    <template v-if="stats">
      <div class="stats-grid">
        <div class="card"><div class="muted">节目</div><h3>{{ stats.podcasts }}</h3></div>
        <div class="card"><div class="muted">单集</div><h3>{{ stats.episodes }}</h3></div>
        <div class="card"><div class="muted">片段</div><h3>{{ stats.segments }}</h3></div>
        <div class="card"><div class="muted">已索引片段</div><h3>{{ stats.search_backend_available ? stats.indexed_segments : '暂不可读取' }}</h3></div>
        <div class="card"><div class="muted">音频时长(h)</div><h3>{{ stats.audio_hours }}</h3></div>
        <div class="card"><div class="muted">元数据索引延迟(s)</div><h3>{{ stats.metadata_index_delay_sec }}</h3></div>
        <div class="card"><div class="muted">全文索引延迟(s)</div><h3>{{ stats.full_index_delay_sec }}</h3></div>
        <div class="card"><div class="muted">成功搜索处理时间 P95(ms)</div><h3>{{ stats.search_latency_p95_ms ?? '暂无样本' }}</h3></div>
      </div>
      <p class="muted">延迟统计：当前 API 进程最近 {{ stats.search_sample_count }} 次成功搜索（最多 1000 次），包含查询向量计算，重启后重置。</p>
      <MetricChart :stats="stats" />
    </template>
    <div class="card row job-filters">
      <span class="muted">任务状态过滤</span>
      <select v-model="statusFilter" aria-label="任务状态" @change="loadJobs(1)">
        <option value="">全部</option>
        <option value="PENDING">PENDING</option>
        <option value="RUNNING">RUNNING</option>
        <option value="SUCCESS">SUCCESS</option>
        <option value="FAILED">FAILED</option>
        <option value="RETRYING">RETRYING</option>
      </select>
    </div>
    <p v-if="jobError" class="error-state" role="alert">任务加载失败：{{ jobError }}</p>
    <p v-if="jobsLoading" role="status">任务加载中…</p>
    <JobStatusBoard v-if="jobs" :items="jobs.items" :total="jobs.total" />
    <nav v-if="jobs" class="row pagination" aria-label="任务分页">
      <button :disabled="jobsLoading || jobs.page <= 1" @click="loadJobs(jobs.page - 1)">上一页任务</button>
      <span>第 {{ jobs.page }} 页，共 {{ jobs.total }} 项</span>
      <button :disabled="jobsLoading || !jobs.has_next" @click="loadJobs(jobs.page + 1)">下一页任务</button>
    </nav>
    <section class="card experiments">
      <h3>检索实验</h3>
      <template v-if="experiment">
        <p>实验 {{ experiment.experiment_id }}</p>
        <p class="muted">仅作当前标注集的回归对照；不将相似度分数当作准确率。</p>
        <table>
          <thead><tr><th>模式</th><th>Recall@10</th><th>MRR</th><th>nDCG@10</th><th>平均延迟(ms)</th></tr></thead>
          <tbody><tr v-for="item in experiment.modes" :key="item.mode"><td>{{ item.mode }}</td>
            <td>{{ item.recall_at_10 ?? '未计算' }}</td><td>{{ item.mrr ?? '未计算' }}</td>
            <td>{{ item.ndcg ?? '未计算' }}</td><td>{{ item.latency_ms ?? '未计算' }}</td></tr></tbody>
        </table>
      </template>
      <p v-else class="muted">暂无已完成实验；运行检索实验脚本后可查看真实结果。</p>
    </section>
  </div>
</template>

<style scoped>
.experiments { overflow-x: auto; }
table, th, td { color: #000; background: transparent; }
th { font-weight: 700; }
.refresh-button { display: inline-flex; align-items: center; justify-content: center; gap: 8px; flex-shrink: 0; }
.stats-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 17px; margin-bottom: 19px; }
.stats-grid .card { margin: 0; padding: 21px; }
.stats-grid .muted { font-size: 12px; min-height: 22px; }
.stats-grid h3 { font-size: 30px; font-weight: 400; margin: 15px 0 0; overflow-wrap: anywhere; }
.admin-view > .muted { font-size: 12px; line-height: 1.9; margin-bottom: 22px; }
.job-filters { padding-block: 15px; }
.job-filters select { font-size: 13px; }
.pagination { margin-bottom: 27px; color: var(--muted); font-size: 13px; }
.experiments h3 { font-size: 25px; margin-top: 0; }
.experiments table { min-width: 570px; }
@media (max-width: 1100px) { .stats-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 760px) { .page-heading { flex-direction: column; align-items: stretch; }.refresh-button { align-self: start; }.stats-grid { gap: 12px; }.stats-grid .card { padding: 18px 15px; }.stats-grid h3 { font-size: 26px; }.stats-grid .muted { font-size: 12px; min-height: 40px; }.experiments h3 { font-size: 23px; } }
</style>
