<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import { usePlayerStore } from "../stores/player";

const player = usePlayerStore();
const audio = ref<HTMLAudioElement | null>(null);
let sourceKey = "";
let generation = 0;
let pendingPlay = false;

function fmt(ms: number): string {
  const seconds = Math.floor(ms / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

function release() {
  generation++;
  pendingPlay = false;
  sourceKey = "";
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
  updateTime();
  player.wantsToPlay = false;
  player.playing = false;
  player.loading = false;
}

function failed() {
  if (player.current) player.reportError("音频加载失败，请点击播放重试。");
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
    @timeupdate="updateTime"
    @play="player.playing = true"
    @pause="player.playing = false"
    @waiting="player.loading = true"
    @canplay="player.loading = false"
    @ended="ended"
    @error="failed"
  ></audio>
  <footer v-if="player.current" class="playerbar" aria-label="音频播放器">
    <div class="info">
      <strong>{{ player.current.episodeTitle }}</strong>
      <span class="time">{{ fmt(player.currentTimeMs) }} / {{ fmt(player.durationMs) }}</span>
    </div>
    <div class="progress">
      <input
        type="range"
        aria-label="播放进度"
        min="0"
        :max="player.durationMs || 1"
        step="1000"
        :value="player.currentTimeMs"
        :disabled="!player.durationMs"
        @input="player.seekTo(Number(($event.target as HTMLInputElement).value))"
      />
      <p v-if="player.error" role="alert">{{ player.error }}</p>
      <p v-else-if="player.loading" role="status">音频加载中…</p>
    </div>
    <div class="row">
      <button @click="player.toggle()">{{ player.wantsToPlay ? "暂停" : "播放" }}</button>
      <button @click="player.clear()">关闭</button>
    </div>
  </footer>
</template>

<style scoped>
.playerbar {
  position: sticky;
  bottom: 0;
  z-index: 10;
  display: grid;
  grid-template-columns: minmax(160px, 240px) 1fr auto;
  gap: 12px;
  align-items: center;
  padding: 10px 16px;
  background: #0f172a;
  color: #f8fafc;
  border-top: 1px solid #1e293b;
}
.info {
  display: grid;
  gap: 4px;
}
.time, .progress p {
  font-size: 13px;
  color: #e2e8f0;
  margin: 0;
}
.progress input {
  width: 100%;
  padding: 0;
}
@media (max-width: 640px) {
  .playerbar { grid-template-columns: 1fr auto; }
  .progress { grid-row: 2; grid-column: 1 / -1; }
}
</style>
