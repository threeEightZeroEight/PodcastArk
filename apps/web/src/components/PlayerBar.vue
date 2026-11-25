<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { RouterLink } from "vue-router";
import { useActivityStore } from "../stores/activity";
import { usePlayerStore } from "../stores/player";
import AppIcon from "./AppIcon.vue";

const player = usePlayerStore();
const activity = useActivityStore();
const audio = ref<HTMLAudioElement | null>(null);
const volume = ref(1);
const muted = ref(false);
const speed = ref(1);
const cover = computed(() => player.current?.podcastId === "realpython"
  ? "/images/real-python-logo.png" : player.current?.coverUrl);
let sourceKey = "";
let generation = 0;
let pendingPlay = false;
let historyRecorded = false;
const minimumListenSeconds = 10;

function fmt(ms: number): string {
  const seconds = Math.floor(ms / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

function release() {
  generation++;
  pendingPlay = false;
  sourceKey = "";
  historyRecorded = false;
  if (!audio.value) return;
  audio.value.pause();
  audio.value.removeAttribute("src");
  audio.value.load();
}

function seek() {
  const media = audio.value;
  if (!media || !player.current || media.readyState < 1) return;
  const requested = player.current.startMs / 1000;
  media.currentTime = Number.isFinite(media.duration)
    ? Math.min(requested, media.duration)
    : requested;
  updateTime();
}

async function play() {
  const media = audio.value;
  if (!media || !player.wantsToPlay || media.readyState < 1 || pendingPlay || !media.paused) return;
  const attempt = generation;
  pendingPlay = true;
  try {
    await media.play();
    if (attempt === generation && !player.wantsToPlay) media.pause();
  } catch (error) {
    if (attempt !== generation || !player.wantsToPlay) return;
    const denied = error instanceof Error && error.name === "NotAllowedError";
    player.reportError(denied
      ? "浏览器未允许自动播放，请点击播放。"
      : "音频播放失败，请点击播放重试。");
  } finally {
    if (attempt === generation) pendingPlay = false;
  }
}

function synchronizeTrack() {
  const media = audio.value;
  if (!media) return;
  const track = player.current;
  if (!track) {
    release();
    return;
  }
  const nextKey = `${track.episodeId}\n${track.audioUrl}`;
  if (nextKey !== sourceKey) {
    release();
    sourceKey = nextKey;
    player.loading = true;
    media.src = track.audioUrl;
    media.load();
  } else {
    seek();
    void play();
  }
}

function updateTime() {
  if (audio.value && player.current) player.currentTimeMs = audio.value.currentTime * 1000;
}

function playedTimeUpdated() {
  updateTime();
  const media = audio.value;
  const track = player.current;
  if (historyRecorded || !media || !track || media.seeking || media.readyState < 1
      || sourceKey !== `${track.episodeId}\n${track.audioUrl}`) return;

  const played = media.played;
  const position = media.currentTime;
  for (let i = 0; i < played.length; i++) {
    if (position - played.start(i) >= minimumListenSeconds && position <= played.end(i)) {
      activity.record({ kind: "listen", episode_id: track.episodeId, position_ms: Math.floor(position * 1000) });
      historyRecorded = true;
      return;
    }
  }
}

function updateDuration() {
  if (audio.value && player.current) {
    player.durationMs = Number.isFinite(audio.value.duration) ? audio.value.duration * 1000 : 0;
  }
}

function loaded() {
  if (!audio.value || !player.current) return;
  updateDuration();
  seek();
  void play();
}

function ended() {
  playedTimeUpdated();
  player.wantsToPlay = false;
  player.playing = false;
  player.loading = false;
}

function failed() {
  if (player.current) player.reportError("音频加载失败，请点击播放重试。");
}

function seekInput(event: Event) {
  if (event.target instanceof HTMLInputElement) player.seekTo(Number(event.target.value));
}

function skip(seconds: number) {
  const target = Math.max(0, player.currentTimeMs + seconds * 1000);
  player.seekTo(player.durationMs ? Math.min(target, player.durationMs) : target);
}

function changeSpeed() {
  const speeds = [1, 1.25, 1.5, 2];
  speed.value = speeds[(speeds.indexOf(speed.value) + 1) % speeds.length];
  if (audio.value) audio.value.playbackRate = speed.value;
}

function changeVolume(event: Event) {
  if (audio.value && event.target instanceof HTMLInputElement) {
    volume.value = Number(event.target.value);
    audio.value.volume = volume.value;
  }
}

function toggleMuted() {
  muted.value = !muted.value;
  if (audio.value) audio.value.muted = muted.value;
}

watch(() => player.current, synchronizeTrack, { flush: "post" });
watch(() => player.wantsToPlay, (wanted) => {
  const media = audio.value;
  if (!media) return;
  if (!wanted) media.pause();
  else if (media.error) {
    player.loading = true;
    media.load();
  } else void play();
}, { flush: "post" });
onMounted(synchronizeTrack);
onBeforeUnmount(() => {
  release();
  player.clear();
});
</script>

<template>
  <audio
    ref="audio"
    preload="metadata"
    @loadedmetadata="loaded"
    @durationchange="updateDuration"
    @timeupdate="playedTimeUpdated"
    @play="player.playing = true"
    @pause="player.playing = false"
    @waiting="player.loading = true"
    @canplay="player.loading = false"
    @ended="ended"
    @error="failed"
  ></audio>
  <footer v-if="player.current" class="playerbar" aria-label="音频播放器">
    <div class="player-identity">
      <img v-if="cover" :src="cover" :alt="player.current.podcastTitle || '节目封面'" class="player-cover" />
      <span v-else class="player-cover cover-fallback"><AppIcon name="brand" :size="28" /></span>
      <div class="info"><RouterLink :to="`/episode/${encodeURIComponent(player.current.episodeId)}`" class="track-title">{{ player.current.episodeTitle }}</RouterLink><span class="player-byline">{{ player.current.podcastTitle || 'PodcastArk' }}</span></div>
    </div>
    <div class="player-transport">
      <div class="transport-buttons"><button class="icon-button skip-control" aria-label="后退 15 秒" title="后退 15 秒" @click="skip(-15)"><AppIcon name="back" :size="18" /></button><button class="icon-button player-toggle" :aria-label="player.wantsToPlay ? '暂停播放' : '播放本集'" @click="player.toggle()"><AppIcon :name="player.wantsToPlay ? 'pause' : 'play'" :size="21" /></button><button class="icon-button skip-control" aria-label="前进 15 秒" title="前进 15 秒" @click="skip(15)"><AppIcon name="forward" :size="18" /></button></div>
      <div class="progress"><span class="time">{{ fmt(player.currentTimeMs) }} / {{ fmt(player.durationMs) }}</span><input type="range" aria-label="播放进度" min="0" :max="player.durationMs || 1" step="1000" :value="player.currentTimeMs" :disabled="!player.durationMs" @input="seekInput" /></div>
    </div>
    <div class="player-options">
      <button class="speed-button" aria-label="切换播放速度" @click="changeSpeed">{{ speed }}×</button><button class="icon-button volume-toggle" :aria-label="muted ? '取消静音' : '静音'" @click="toggleMuted"><AppIcon :name="muted || !volume ? 'muted' : 'volume'" :size="19" /></button><input class="volume-slider" type="range" aria-label="音量" min="0" max="1" step="0.05" :value="volume" @input="changeVolume" /><button class="icon-button player-close" aria-label="关闭播放器" @click="player.clear()"><AppIcon name="close" :size="18" /></button>
    </div>
    <p v-if="player.error" class="playback-notice" role="alert">{{ player.error }}</p><p v-else-if="player.loading" class="playback-notice" role="status">音频加载中…</p>
  </footer>
</template>

<style scoped>
.playerbar { position: fixed; inset: auto 0 0; z-index: 45; display: grid; grid-template-columns: minmax(220px, 1fr) minmax(300px, 1.2fr) minmax(190px, .7fr); gap: 4px 26px; align-items: center; min-height: 110px; padding: 10px 28px; border-top: 1px solid var(--line-strong); background: color-mix(in srgb, var(--sidebar-bg) 96%, transparent); backdrop-filter: blur(20px); }
.player-identity { display: flex; align-items: center; gap: 12px; min-width: 0; }
.player-cover { width: 46px; height: 46px; border-radius: 7px; object-fit: cover; flex-shrink: 0; }
.cover-fallback { display: inline-flex; align-items: center; justify-content: center; background: var(--accent-soft); color: var(--accent); }
.info { display: grid; gap: 4px; min-width: 0; }
.track-title { font: 500 15px/1.4 var(--font-reading); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 350px; }
.player-byline { font-size: 12px; color: var(--muted); }
.player-transport { min-width: 0; }
.transport-buttons { display: flex; align-items: center; justify-content: center; gap: 13px; }
.transport-buttons .icon-button { color: var(--muted); }
.transport-buttons .player-toggle { background: var(--accent); color: var(--on-accent); }
.transport-buttons .player-toggle:hover { background: var(--accent-hover); }
.progress { display: flex; align-items: center; gap: 14px; }
.time { font-size: 12px; font-variant-numeric: tabular-nums; color: var(--muted); white-space: nowrap; }
input[type="range"] { appearance: none; background: transparent; padding: 0; border: 0; min-height: 44px; height: 44px; cursor: pointer; width: 100%; }
input[type="range"]::-webkit-slider-runnable-track { height: 3px; border-radius: 3px; background: var(--line-strong); }
input[type="range"]::-webkit-slider-thumb { appearance: none; height: 9px; width: 9px; border-radius: 50%; background: var(--accent); margin-top: -3px; }
.player-options { display: flex; gap: 7px; align-items: center; justify-content: end; }
.player-options .icon-button { color: var(--muted); }
.speed-button { min-width: 44px; border: 0; background: transparent; padding: 0 5px; font-size: 12px; font-weight: 600; }
.volume-slider { max-width: 75px; }
.playback-notice { grid-column: 1 / -1; font-size: 13px; line-height: 1.7; color: var(--warning); margin: 0; }
@media (max-width: 1100px) { .playerbar { grid-template-columns: minmax(180px, 1fr) minmax(240px, 1.2fr) auto; gap: 5px 15px; padding-inline: 20px; }.volume-slider, .volume-toggle { display: none; }.track-title { max-width: 260px; } }
@media (max-width: 760px) {
  .playerbar { grid-template-columns: minmax(0, 1fr) auto; gap: 0 10px; min-height: 124px; padding: 10px 16px 0; }
  .player-identity { grid-row: 1; grid-column: 1; gap: 10px; min-height: 58px; padding-right: 48px; }
  .player-cover { width: 41px; height: 41px; }
  .track-title { font-size: 14px; max-width: 100%; }
  .player-byline { font-size: 12px; }
  .player-transport { display: contents; }
  .transport-buttons { grid-row: 1; grid-column: 1 / -1; justify-content: end; padding-right: 44px; pointer-events: none; }
  .transport-buttons .player-toggle { pointer-events: auto; }
  .skip-control { display: none; }
  .progress { grid-column: 1 / -1; grid-row: 2; gap: 12px; }
  .time { font-size: 12px; }
  .player-options { grid-row: 1; grid-column: 2; }
  .speed-button, .volume-slider, .volume-toggle { display: none; }
  .player-close { width: 44px; height: 44px; }
  .playback-notice { grid-row: 3; padding-bottom: 9px; font-size: 12px; }
}
</style>
