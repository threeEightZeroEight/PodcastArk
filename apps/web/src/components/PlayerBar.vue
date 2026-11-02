<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import WaveSurfer from "wavesurfer.js";
import { usePlayerStore } from "../stores/player";

const player = usePlayerStore();
const container = ref<HTMLDivElement | null>(null);
let ws: WaveSurfer | null = null;

function fmt(ms: number): string {
  const s = Math.floor(ms / 1000);
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}

function destroy() {
  ws?.destroy();
  ws = null;
}

function build(url: string) {
  destroy();
  if (!container.value) return;
  ws = WaveSurfer.create({
    container: container.value,
    height: 48,
    waveColor: "#cbd5e1",
    progressColor: "#2563eb",
  });
  ws.load(url);
}

onMounted(() => {
  if (player.current?.audioUrl) build(player.current.audioUrl);
});

watch(
  () => player.current?.audioUrl,
  (url) => {
    if (url) build(url);
  },
);

watch(
  () => [player.current?.segmentId, player.current?.startMs],
  () => {
    if (ws && player.current) {
      const ratio = 0; // 时长未知时先从头 seek 到时间点
      ws.once("ready", () => {
        try {
          ws?.setTime(player.current ? player.current.startMs / 1000 : 0);
        } catch {
          /* ignore */
        }
      });
      void ratio;
    }
  },
);

watch(
  () => player.playing,
  (playing) => {
    if (!ws) return;
    if (playing) ws.play().catch(() => undefined);
    else ws.pause();
  },
);

onBeforeUnmount(destroy);
</script>

<template>
  <footer v-if="player.current" class="playerbar">
    <div class="info">
      <strong>{{ player.current.episodeTitle }}</strong>
      <span class="muted"> · {{ fmt(player.current.startMs) }}</span>
    </div>
    <div ref="container" class="wave"></div>
    <div class="row">
      <button @click="player.toggle()">{{ player.playing ? "暂停" : "播放" }}</button>
      <button @click="player.clear()">关闭</button>
    </div>
  </footer>
</template>

<style scoped>
.playerbar {
  position: fixed;
  bottom: 0;
  left: 0;
  right: 0;
  display: grid;
  grid-template-columns: 240px 1fr auto;
  gap: 12px;
  align-items: center;
  padding: 10px 16px;
  background: #0f172a;
  color: #f8fafc;
  border-top: 1px solid #1e293b;
}
.wave {
  min-width: 120px;
}
</style>