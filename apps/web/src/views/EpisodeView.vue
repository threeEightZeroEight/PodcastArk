<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import TranscriptViewer from "../components/TranscriptViewer.vue";
import { fetchEpisode, fetchTranscript } from "../api/client";
import type { Episode, TranscriptResponse } from "../api/types";
import { usePlayerStore } from "../stores/player";

const route = useRoute();
const router = useRouter();
const player = usePlayerStore();
const episode = ref<Episode | null>(null);
const transcript = ref<TranscriptResponse | null>(null);
const error = ref("");
const transcriptError = ref("");
const episodeId = computed(() => String(route.params.id || ""));
const activeMs = computed(() => player.current?.episodeId === episodeId.value
  ? player.currentTimeMs : undefined);

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "加载失败，请稍后重试。";
}

function seek(ms: number) {
  if (!episode.value?.audio_url) return;
  player.playSegment({
    episodeId: episode.value.episode_id,
    episodeTitle: episode.value.title,
    audioUrl: episode.value.audio_url,
    startMs: ms,
  });
}

function applyTimestamp() {
  if (episode.value?.episode_id !== episodeId.value) return;
  const value = Array.isArray(route.query.t) ? route.query.t[0] : route.query.t;
  if (typeof value !== "string" || !value.trim()) return;
  const seconds = Number(value);
  if (Number.isFinite(seconds) && seconds >= 0 && seconds <= Number.MAX_SAFE_INTEGER / 1000) {
    seek(seconds * 1000);
  }
}

watch(episodeId, (id, _previous, onCleanup) => {
  let cancelled = false;
  onCleanup(() => { cancelled = true; });
  episode.value = null;
  transcript.value = null;
  error.value = "";
  transcriptError.value = "";
  fetchEpisode(id).then((data) => {
    if (cancelled) return;
    episode.value = data;
    applyTimestamp();
  }).catch((cause: unknown) => {
    if (!cancelled) error.value = errorMessage(cause);
  });
  fetchTranscript(id).then((data) => {
    if (!cancelled) transcript.value = data;
  }).catch((cause: unknown) => {
    if (!cancelled) transcriptError.value = errorMessage(cause);
  });
}, { immediate: true });

watch(() => route.query.t, applyTimestamp);
</script>

<template>
  <div>
    <button class="muted" style="border: none; background: none" @click="router.back()">← 返回</button>
    <p v-if="error" class="skip" role="alert">{{ error }}</p>
    <template v-if="episode">
      <h2>{{ episode.title }}</h2>
      <p class="muted">
        {{ episode.podcast_title }} · 状态 {{ episode.status }} ·
        {{ episode.duration_sec ? Math.round(episode.duration_sec / 60) : "?" }} 分钟
      </p>
      <p v-if="episode.audio_url">
        <button @click="seek(0)">从头播放</button>
        <span class="muted"> 点击转写时间可定位播放。</span>
      </p>
      <p v-else class="muted">这集暂时没有可播放的音频。</p>
      <TranscriptViewer
        v-if="transcript"
        :segments="transcript.segments"
        :active-ms="activeMs"
        @seek="seek"
      />
      <p v-else-if="transcriptError" class="skip" role="alert">转写加载失败：{{ transcriptError }}</p>
      <p v-else class="muted" role="status">转写加载中…</p>
    </template>
    <p v-else-if="!error" class="muted" role="status">单集加载中…</p>
  </div>
</template>
