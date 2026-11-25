<script setup lang="ts">
import { computed, ref } from "vue";
import { RouterLink } from "vue-router";
import { fetchEpisode } from "../api/client";
import { errorMessage } from "../api/errors";
import { usePlayerStore } from "../stores/player";
import AppIcon from "./AppIcon.vue";

const props = withDefaults(defineProps<{
  episodeId: string;
  title: string;
  coverUrl?: string | null;
  to?: string;
  caption?: string;
  reason?: string;
  startMs?: number;
}>(), { startMs: 0 });
const player = usePlayerStore();
const loading = ref(false);
const error = ref("");
const failedCover = ref<string | null>();
const target = computed(() => props.to || `/episode/${encodeURIComponent(props.episodeId)}`);
const tones = [
  { background: "#c0d5cd", ink: "#243c30" },
  { background: "#d9cdb3", ink: "#443a25" },
  { background: "#d1d4b0", ink: "#3e4528" },
  { background: "#c4ceda", ink: "#2c4052" },
];
const tone = computed(() => {
  let hash = 0;
  for (const char of props.episodeId) hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
  return tones[hash % tones.length];
});
const artWord = computed(() => {
  const word = ["Memory", "Security", "Agents", "Django", "Data", "Open", "Async", "Python"]
    .find(value => props.title.toLowerCase().includes(value.toLowerCase()));
  return word || props.title.split(/[\s:]+/)[0].slice(0, 10);
});

async function play() {
  if (loading.value) return;
  loading.value = true;
  error.value = "";
  try {
    const episode = await fetchEpisode(props.episodeId);
    if (!episode.audio_url) { error.value = "这集暂时没有可播放的音频。"; return; }
    player.playSegment({ episodeId: episode.episode_id, episodeTitle: episode.title,
      audioUrl: episode.audio_url, startMs: props.startMs, podcastId: episode.podcast_id,
      podcastTitle: episode.podcast_title || undefined, coverUrl: episode.cover_url || undefined });
  } catch (cause) { error.value = errorMessage(cause); }
  finally { loading.value = false; }
}
</script>

<template>
  <article class="episode-tile">
    <div class="tile-visual" :style="{ '--tile-bg': tone.background, '--tile-ink': tone.ink }">
      <RouterLink :to="target" class="tile-art" :aria-label="`打开单集：${title}`">
        <img v-if="coverUrl && coverUrl !== failedCover" :key="coverUrl" :src="coverUrl" class="tile-cover"
          alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" @error="failedCover = coverUrl" />
        <template v-else>
          <span class="tile-word" aria-hidden="true">{{ artWord }}.</span>
          <span class="tile-rings" aria-hidden="true"></span>
          <span class="tile-caption">{{ caption || (startMs ? '从原文片段听起' : '音频单集') }}</span>
        </template>
      </RouterLink>
      <button class="icon-button tile-play" :disabled="loading" :aria-label="`播放：${title}`" @click="play">
        <span v-if="loading" class="tile-spinner" aria-hidden="true"></span><AppIcon v-else name="play" :size="21" />
      </button>
    </div>
    <h3><RouterLink :to="target">{{ title }}</RouterLink></h3>
    <p v-if="reason" class="tile-reason">{{ reason }}</p>
    <RouterLink v-if="startMs" :to="target" class="tile-timestamp"><AppIcon name="clock" :size="14" />定位收听</RouterLink>
    <p v-if="error" class="tile-error" role="alert">{{ error }}</p>
  </article>
</template>

<style scoped>
.episode-tile { min-width: 0; }
.tile-visual { position: relative; isolation: isolate; border-radius: 10px; background: var(--tile-bg); color: var(--tile-ink); overflow: hidden; aspect-ratio: var(--tile-aspect, 2.35); }
.tile-art { display: flex; flex-direction: column; justify-content: space-between; min-height: 100%; padding: 19px 18px 15px; color: inherit; }
.tile-art:hover { color: inherit; }
.tile-cover { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; }
.tile-word { font: 500 clamp(27px, 2.6vw, 37px)/1.05 var(--font-reading); letter-spacing: -1.4px; z-index: 1; }
.tile-caption { font-size: 12px; z-index: 1; padding-right: 36px; }
.tile-rings { position: absolute; width: 160px; height: 160px; right: -38px; bottom: -85px; border-radius: 50%; border: 25px solid currentColor; opacity: .12; }
.tile-rings::after { content: ""; position: absolute; inset: 15px; border: 12px solid currentColor; border-radius: 50%; }
.tile-play { position: absolute; right: 10px; bottom: 10px; z-index: 2; color: var(--accent); background: var(--surface); box-shadow: 0 4px 10px var(--shadow); }
.tile-play:hover:not(:disabled) { background: var(--on-accent); transform: scale(1.04); }
.episode-tile h3 { font-size: 18px; line-height: 1.5; margin: 14px 0 7px; font-weight: 500; letter-spacing: -.15px; }
.episode-tile h3 a { display: inline-flex; align-items: center; min-height: 44px; }
.tile-reason { font-size: 12px; color: var(--muted); line-height: 1.8; margin: 0; }
.tile-timestamp { min-height: 44px; display: inline-flex; align-items: center; gap: 7px; font-size: 12px; color: var(--accent); }
.tile-error { font-size: 13px; line-height: 1.7; color: var(--warning); margin: 10px 0 0; }
.tile-spinner { width: 17px; height: 17px; border: 2px solid var(--line); border-top-color: var(--accent); border-radius: 50%; animation: spin 1s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
@media (max-width: 760px) {
  .tile-visual { aspect-ratio: var(--tile-aspect, 1.35); }
  .tile-art { padding: 17px 12px 13px; }
  .tile-word { font-size: 25px; letter-spacing: -.8px; }
  .tile-caption { font-size: 12px; max-width: 110px; padding-right: 25px; }
  .tile-play { right: 7px; bottom: 8px; }
  .episode-tile h3 { font-size: 17px; line-height: 1.6; margin-top: 12px; }
  .tile-reason { font-size: 12px; }
}
</style>
