<script setup lang="ts">
import type { JobListItem } from "../api/types";

defineProps<{ items: JobListItem[]; total: number }>();
</script>

<template>
  <div class="card">
    <p class="muted">共 {{ total }} 个任务（当前页 {{ items.length }}）</p>
    <table>
      <thead>
        <tr>
          <th>job_id</th>
          <th>类型</th>
          <th>状态</th>
          <th>重试</th>
          <th>错误</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="job in items" :key="job.job_id">
          <td class="mono">{{ job.job_id.slice(0, 10) }}</td>
          <td>{{ job.job_type }}</td>
          <td :class="{ skip: job.status === 'FAILED' }">{{ job.status }}</td>
          <td>{{ job.retry_count }}</td>
          <td class="muted">{{ job.error || "-" }}</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.mono {
  font-family: ui-monospace, monospace;
  font-size: 12px;
}
</style>