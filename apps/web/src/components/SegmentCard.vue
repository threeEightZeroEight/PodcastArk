<script setup lang="ts">
import { computed } from "vue";
import type { SearchHit } from "../api/types";
import { usePlayerStore } from "../stores/player";

const props = defineProps<{ hit: SearchHit }>();
const emit = defineEmits<{ (e: "open-episode", episodeId: string): void }>();
const player = usePlayerStore();
const highlighted = computed(() => {
  let emphasis = false;
  return (props.hit.highlight || props.hit.text).split(/(<\/?em>)/gi).flatMap((text) => {
    if (/^<em>$/i.test(text)) { emphasis = true; return []; }
    if (/^<\/em>$/i.test(text)) { emphasis = false; return []; }
    return [{ text, emphasis }];
  });
});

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
    podcastId: props.hit.podcast_id,
    podcastTitle: props.hit.podcast_title,
  });
}
</script>

<template>
  <div class="card">
    <div class="row" style="justify-content: space-between">
      <button class="link" @click="emit('open-episode', hit.episode_id)">{{ hit.episode_title }}</button>
      <span class="muted">{{ fmt(hit.start_ms) }}–{{ fmt(hit.end_ms) }} · {{ hit.reason }}</span>
    </div>
    <p style="margin: 6px 0">
      <template v-for="(part, index) in highlighted" :key="index">
        <em v-if="part.emphasis">{{ part.text }}</em><span v-else>{{ part.text }}</span>
      </template>
    </p>
    <div class="row">
      <span v-for="t in hit.topics || []" :key="t.id" class="tag">{{ t.name }}</span>
      <button @click="play">播放片段</button>
      <RouterLink :to="hit.jump_url" class="muted">定位到 {{ fmt(hit.start_ms) }}</RouterLink>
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
