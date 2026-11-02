<script setup lang="ts">
import type { SearchHit } from "../api/types";
import { usePlayerStore } from "../stores/player";

const props = defineProps<{ hit: SearchHit }>();
const emit = defineEmits<{ (e: "open-episode", episodeId: string): void }>();
const player = usePlayerStore();

function fmt(ms: number): string {
  const s = Math.floor(ms / 1000);
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}

function play() {
  player.playSegment({
    episodeId: props.hit.episode_id,
    episodeTitle: props.hit.episode_title,
    audioUrl: props.hit.audio_url,
    startMs: props.hit.start_ms,
    segmentId: props.hit.segment_id,
  });
}
</script>

<template>
  <div class="card">
    <div class="row" style="justify-content: space-between">
      <button class="link" @click="emit('open-episode', hit.episode_id)">{{ hit.episode_title }}</button>
      <span class="muted">{{ fmt(hit.start_ms) }}–{{ fmt(hit.end_ms) }} · {{ hit.reason }}</span>
    </div>
    <p style="margin: 6px 0" v-html="hit.highlight || hit.text"></p>
    <div class="row">
      <span v-for="t in hit.topics || []" :key="t.id" class="tag">{{ t.name }}</span>
      <button @click="play">播放片段</button>
      <a :href="hit.jump_url" class="muted">跳转 {{ hit.jump_url }}</a>
    </div>
  </div>
</template>

<style scoped>
button.link {
  border: none;
  background: none;
  color: var(--accent);
  padding: 0;
  font-weight: 600;
}
</style>