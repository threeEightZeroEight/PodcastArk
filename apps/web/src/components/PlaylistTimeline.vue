<script setup lang="ts">
import type { PlaylistResponse } from "../api/types";

defineProps<{ data: PlaylistResponse }>();

function fmt(ms: number): string {
  const s = Math.floor(ms / 1000);
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}
</script>

<template>
  <div class="card">
    <h3>{{ data.title }} · {{ data.total_duration_min }} 分钟</h3>
    <ol class="timeline">
      <li v-for="item in data.items" :key="item.segment_id">
        <div class="row" style="justify-content: space-between">
          <strong>{{ item.episode_title }}（{{ fmt(item.start_ms) }}–{{ fmt(item.end_ms) }}）</strong>
        </div>
        <p class="muted">{{ item.summary }}</p>
        <p class="muted">理由：{{ item.reason }}</p>
      </li>
    </ol>
  </div>
</template>

<style scoped>
h3 {
  margin: 0 0 10px;
}
.timeline li {
  margin-bottom: 10px;
}
</style>