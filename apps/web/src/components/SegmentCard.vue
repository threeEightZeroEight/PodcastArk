<script setup lang="ts">
import { computed } from "vue";
import type { SearchHit } from "../api/types";
import { usePlayerStore } from "../stores/player";
import AppIcon from "./AppIcon.vue";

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
  <article class="card segment-result">
    <div class="result-source"><AppIcon name="book" :size="17" /><span>{{ hit.podcast_title }}</span><time>{{ fmt(hit.start_ms) }}–{{ fmt(hit.end_ms) }}</time></div>
    <h2><button class="result-title" @click="emit('open-episode', hit.episode_id)">{{ hit.episode_title }}</button></h2>
    <blockquote class="result-excerpt">
      <template v-for="(part, index) in highlighted" :key="index">
        <em v-if="part.emphasis">{{ part.text }}</em><span v-else>{{ part.text }}</span>
      </template>
    </blockquote>
    <div class="result-actions">
      <button class="segment-play" @click="play"><AppIcon name="play" :size="16" />播放片段<span>{{ fmt(hit.start_ms) }}</span></button>
      <RouterLink :to="hit.jump_url">阅读上下文</RouterLink>
      <details class="match-details"><summary>匹配说明</summary><div><p>{{ hit.reason }}</p><RouterLink v-for="topic in hit.topics || []" :key="topic.id" class="tag" :to="{ path: '/explore', query: { topic: topic.id } }">{{ topic.name }}</RouterLink></div></details>
    </div>
  </article>
</template>

<style scoped>
.segment-result { padding: 24px 27px 19px; }
.result-source { display: flex; gap: 9px; align-items: center; color: var(--muted); font-size: 12px; margin-bottom: 12px; }
.result-source > span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.result-source time { margin-left: auto; white-space: nowrap; font-variant-numeric: tabular-nums; }
h2 { font-size: 23px; margin: 0 0 10px; line-height: 1.45; }
.result-title { display: block; font: inherit; text-align: left; padding: 0; border: 0; background: transparent; min-height: 44px; color: var(--fg); }
.result-title:hover { background: transparent; color: var(--accent); }
.result-excerpt { margin: 0 0 17px; font: 400 18px/1.9 var(--font-reading); color: var(--fg); overflow-wrap: anywhere; }
.result-actions { display: flex; align-items: center; gap: 22px; flex-wrap: wrap; }
.segment-play { display: inline-flex; align-items: center; gap: 7px; color: var(--accent); background: var(--accent-soft); border-color: var(--accent-line); font-size: 13px; padding-inline: 13px; }
.segment-play > span { font-size: 12px; margin-left: 5px; }
.result-actions > a { display: inline-flex; align-items: center; min-height: 44px; font-size: 13px; color: var(--accent); }
.match-details { margin-left: auto; font-size: 12px; color: var(--muted); max-width: 100%; }
.match-details summary { display: inline-flex; align-items: center; min-height: 44px; cursor: pointer; list-style: none; text-decoration: underline; text-decoration-color: var(--line-strong); text-underline-offset: 5px; }
.match-details > div { padding: 16px; background: var(--surface-soft); border: 1px solid var(--line); border-radius: 8px; }
.match-details p { line-height: 1.8; margin-bottom: 11px; }
.match-details .tag { min-height: 44px; font-size: 12px; margin-block: 3px; }
@media (max-width: 760px) {
  .segment-result { padding: 21px 18px 14px; }
  .result-source { font-size: 12px; gap: 7px; flex-wrap: wrap; }
  .result-source time { margin-left: 24px; }
  h2 { font-size: 22px; line-height: 1.5; margin-bottom: 10px; }
  .result-excerpt { font-size: 18px; line-height: 1.85; }
  .result-actions { gap: 5px 16px; }
  .match-details { margin-left: 0; }
}
</style>
