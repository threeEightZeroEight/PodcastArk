<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import TranscriptViewer from "../components/TranscriptViewer.vue";
import { fetchEpisode, fetchTranscript } from "../api/client";
import { errorMessage } from "../api/errors";
import type { Episode, TranscriptResponse } from "../api/types";
import { usePlayerStore } from "../stores/player";

const route = useRoute();
const router = useRouter();
const player = usePlayerStore();
const episode = ref<Episode | null>(null);
const transcript = ref<TranscriptResponse | null>(null);
const error = ref("");
const transcriptError = ref("");
const transcriptLoading = ref(false);
const followPlayback = ref(true);
let transcriptRequest = 0;
const episodeId = computed(() => String(route.params.id || ""));
const activeMs = computed(() => player.current?.episodeId === episodeId.value
  ? player.currentTimeMs : undefined);

function timestampMs(): number | undefined {
  const value = Array.isArray(route.query.t) ? route.query.t[0] : route.query.t;
  if (typeof value !== "string" || !value.trim()) return;
  const seconds = Number(value);
  return Number.isFinite(seconds) && seconds >= 0 && seconds <= Number.MAX_SAFE_INTEGER / 1000
    ? seconds * 1000 : undefined;
}

async function loadPage(page: { offset?: number; around_ms?: number } = {}) {
  const request = ++transcriptRequest;
  transcriptLoading.value = true;
  transcriptError.value = "";
  try {
    const data = await fetchTranscript(episodeId.value, page);
    if (request === transcriptRequest) transcript.value = data;
  } catch (cause) {
    if (request === transcriptRequest) transcriptError.value = errorMessage(cause);
  } finally {
    if (request === transcriptRequest) transcriptLoading.value = false;
  }
}

function goToPage(offset: number) {
  followPlayback.value = false;
  void loadPage({ offset });
}

function followPosition() {
  followPlayback.value = true;
  void loadPage({ around_ms: Math.floor(activeMs.value ?? timestampMs() ?? 0) });
}

function seek(ms: number) {
  if (!episode.value?.audio_url) return;
  player.playSegment({
    episodeId: episode.value.episode_id,
    episodeTitle: episode.value.title,
    audioUrl: episode.value.audio_url,
    startMs: ms,
    podcastId: episode.value.podcast_id,
    podcastTitle: episode.value.podcast_title || undefined,
    coverUrl: episode.value.cover_url || undefined,
  });
}

function applyTimestamp() {
  if (episode.value?.episode_id !== episodeId.value) return;
  const ms = timestampMs();
  if (ms !== undefined) seek(ms);
}

watch(episodeId, (id, _previous, onCleanup) => {
  let cancelled = false;
  onCleanup(() => { cancelled = true; transcriptRequest++; });
  episode.value = null;
  transcript.value = null;
  error.value = "";
  transcriptError.value = "";
  followPlayback.value = true;
  fetchEpisode(id).then((data) => {
    if (cancelled) return;
    episode.value = data;
    applyTimestamp();
  }).catch((cause: unknown) => {
    if (!cancelled) error.value = errorMessage(cause);
  });
  const ms = timestampMs();
  void loadPage(ms === undefined ? {} : { around_ms: Math.floor(ms) });
}, { immediate: true });

watch(() => route.query.t, applyTimestamp);
watch(() => player.current, (track) => {
  if (!track || track.episodeId !== episodeId.value || transcriptLoading.value) return;
  const page = transcript.value;
  const first = page?.segments[0];
  const last = page?.segments[page.segments.length - 1];
  if (first && last && (track.startMs < first.start_ms || track.startMs >= last.end_ms)) {
    followPlayback.value = true;
    void loadPage({ around_ms: Math.floor(track.startMs) });
  }
});
watch(activeMs, (ms) => {
  const page = transcript.value;
  const last = page?.segments[page.segments.length - 1];
  if (followPlayback.value && !transcriptLoading.value && ms !== undefined
    && page?.has_next && last && ms >= last.end_ms) {
    void loadPage({ offset: page.offset + page.segments.length });
  }
});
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
      <p v-if="transcriptError" class="skip" role="alert">
        转写加载失败：{{ transcriptError }} <button @click="followPosition">重试</button>
      </p>
      <p v-if="transcriptLoading" class="muted" role="status">转写加载中…</p>
      <nav v-if="transcript" class="card row" aria-label="转写分页">
        <span>第 {{ transcript.total ? transcript.offset + 1 : 0 }}–{{ transcript.offset + transcript.segments.length }} 段，共 {{ transcript.total }} 段</span>
        <button :disabled="transcriptLoading || transcript.offset === 0"
          @click="goToPage(Math.max(0, transcript.offset - transcript.limit))">上一页转写</button>
        <button :disabled="transcriptLoading || !transcript.has_next"
          @click="goToPage(transcript.offset + transcript.segments.length)">下一页转写</button>
        <button :disabled="transcriptLoading || activeMs === undefined" @click="followPosition">定位当前播放</button>
      </nav>
    </template>
    <p v-else-if="!error" class="muted" role="status">单集加载中…</p>
  </div>
</template>
