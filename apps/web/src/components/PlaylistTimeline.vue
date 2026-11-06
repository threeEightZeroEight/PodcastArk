<script setup lang="ts">
import type { PlaylistResponse } from "../api/types";

defineProps<{ data: PlaylistResponse }>();

function fmt(ms: number): string {
  const s = Math.floor(ms / 1000);
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}
</script>

<template>
  <div class="card playlist-result">
    <h3>{{ data.title }}</h3><p class="playlist-caption">{{ data.items.length }} 个片段，合计 {{ data.total_duration_min }} 分钟</p>
    <ol class="timeline">
      <li v-for="item in data.items" :key="item.segment_id">
        <div class="row" style="justify-content: space-between">
          <h4>{{ item.episode_title }}</h4><span class="timeline-time">{{ fmt(item.start_ms) }}–{{ fmt(item.end_ms) }}</span>
        </div>
        <p class="muted">{{ item.summary }}</p>
        <p class="muted">理由：{{ item.reason }}</p>
      </li>
    </ol>
  </div>
</template>

<style scoped>
h3 { margin: 0 0 12px; font-size: 28px; }
.playlist-caption { font-size: 13px; color: #bed0a4; margin-bottom: 23px; }
.timeline { padding-left: 25px; }
.timeline li { margin-bottom: 22px; border-top: 1px solid #435932; padding: 22px 0 0 9px; }
.timeline li::marker { color: #d2e4b5; font-family: var(--font-ui); font-size: 13px; }
h4 { font-size: 21px; line-height: 1.5; margin: 0; font-weight: 400; }
.timeline-time { color: #d0e3b1; font-size: 12px; white-space: nowrap; }
.timeline .muted { font: 400 16px/1.9 var(--font-reading); margin-top: 13px; margin-bottom: 0; color: #c4d5b0; }
@media (max-width: 760px) { h3 { font-size: 25px; } h4 { font-size: 20px; }.timeline li { padding-left: 5px; } }
</style>
