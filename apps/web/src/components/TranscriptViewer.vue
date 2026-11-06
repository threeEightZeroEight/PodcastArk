<script setup lang="ts">
import { computed, ref, watch } from "vue";
import type { TranscriptSegment } from "../api/types";

const props = defineProps<{ segments: TranscriptSegment[]; activeMs?: number }>();
const emit = defineEmits<{ (e: "seek", ms: number): void }>();
const container = ref<HTMLDivElement | null>(null);
const activeId = computed(() => {
  const ms = props.activeMs;
  return ms === undefined ? undefined
    : props.segments.find((seg) => ms >= seg.start_ms && ms < seg.end_ms)?.segment_id;
});

watch(activeId, () => {
  const list = container.value;
  const active = list?.querySelector<HTMLElement>('[aria-current="true"]');
  if (!list || !active) return;
  const bounds = list.getBoundingClientRect();
  const row = active.getBoundingClientRect();
  if (row.top < bounds.top || row.bottom > bounds.bottom) {
    list.scrollTop += row.top - bounds.top - list.clientHeight / 3;
  }
}, { flush: "post" });

function fmt(ms: number): string {
  const s = Math.floor(ms / 1000);
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}
</script>

<template>
  <div ref="container" class="card transcript" aria-label="单集转写">
    <p class="muted">共 {{ segments.length }} 段（点击定位播放）</p>
    <button
      v-for="seg in segments"
      :key="seg.segment_id"
      type="button"
      class="seg"
      :class="{ active: activeId === seg.segment_id }"
      :aria-current="activeId === seg.segment_id ? 'true' : undefined"
      @click="emit('seek', seg.start_ms)"
    >
      <span class="ts">{{ fmt(seg.start_ms) }}</span>
      <span>{{ seg.text }}</span>
    </button>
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
  width: 100%;
  padding: 6px 4px;
  text-align: left;
  background: transparent;
  border: none;
  border-radius: 0;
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
