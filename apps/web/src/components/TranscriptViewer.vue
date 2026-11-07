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
    <p class="transcript-caption">当前页 {{ segments.length }} 段原文，点击时间戳开始收听。</p>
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
      <span class="transcript-text">{{ seg.text }}</span>
    </button>
  </div>
</template>

<style scoped>
.transcript { max-height: 65vh; min-height: 200px; overflow-y: auto; overscroll-behavior: contain; padding: 0 18px 15px; background: var(--surface-soft); scrollbar-width: thin; scrollbar-color: var(--line-strong) var(--surface-soft); }
.transcript-caption { position: sticky; top: 0; padding: 17px 13px 16px; margin: 0 0 3px; background: var(--surface-soft); border-bottom: 1px solid var(--line); color: var(--muted); font-size: 12px; z-index: 1; }
.seg { display: grid; grid-template-columns: 61px minmax(0, 1fr); gap: 17px; width: 100%; padding: 17px 13px; text-align: left; background: transparent; border: 0; border-left: 2px solid transparent; border-bottom: 1px solid var(--line); border-radius: 0; align-items: baseline; }
.seg:hover { background: var(--hover); border-color: var(--accent-line); }
.seg.active { background: var(--accent-soft); border-left-color: var(--accent); }
.ts { color: var(--accent); font-family: var(--font-ui); font-size: 12px; font-variant-numeric: tabular-nums; padding-block: 3px; }
.seg.active .ts { font-weight: 650; }
.transcript-text { font: 400 18px/1.9 var(--font-reading); color: var(--fg); }
@media (max-width: 760px) {
  .transcript { padding-inline: 8px; max-height: 70vh; }
  .transcript-caption { padding-inline: 9px; font-size: 12px; line-height: 1.9; }
  .seg { grid-template-columns: 45px minmax(0, 1fr); gap: 10px; padding: 15px 9px; }
  .transcript-text { font-size: 17px; line-height: 1.9; }
  .ts { font-size: 12px; }
}
</style>
