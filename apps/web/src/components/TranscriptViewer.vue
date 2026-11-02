<script setup lang="ts">
import type { TranscriptSegment } from "../api/types";

defineProps<{ segments: TranscriptSegment[]; activeMs?: number }>();
const emit = defineEmits<{ (e: "seek", ms: number): void }>();

function fmt(ms: number): string {
  const s = Math.floor(ms / 1000);
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}
</script>

<template>
  <div class="card transcript">
    <p class="muted">共 {{ segments.length }} 段（点击定位播放）</p>
    <div
      v-for="seg in segments"
      :key="seg.segment_id"
      class="seg"
      :class="{ active: activeMs !== undefined && activeMs >= seg.start_ms && activeMs < seg.end_ms }"
      @click="emit('seek', seg.start_ms)"
    >
      <span class="ts">{{ fmt(seg.start_ms) }}</span>
      <span>{{ seg.text }}</span>
    </div>
  </div>
</template>

<style scoped>
.transcript {
  max-height: 460px;
  overflow-y: auto;
}
.seg {
  display: grid;
  grid-template-columns: 56px 1fr;
  gap: 8px;
  padding: 6px 4px;
  border-bottom: 1px solid var(--line);
  cursor: pointer;
}
.seg.active {
  background: #eff6ff;
}
.ts {
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
</style>