<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import AppIcon from "../components/AppIcon.vue";
import TranscriptViewer from "../components/TranscriptViewer.vue";
import { fetchEpisode, fetchTranscript } from "../api/client";
import { errorMessage } from "../api/errors";
import type { Episode, TranscriptResponse } from "../api/types";
import { usePlayerStore } from "../stores/player";

const route = useRoute();
const router = useRouter();
const player = usePlayerStore();
const episode = ref<Episode | null>(null);
const artwork = computed(() => episode.value?.podcast_id === "realpython"
  ? "/images/real-python-podcast.jpg" : episode.value?.cover_url);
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
  <div class="episode-view">
    <button class="back-link" @click="router.back()"><AppIcon name="chevron" :size="17" />返回上一页</button>
    <p v-if="error" class="error-state" role="alert">{{ error }}</p>
    <template v-if="episode">
      <header class="episode-overview" :class="{ 'with-artwork': artwork }">
        <img v-if="artwork" :src="artwork" :alt="`${episode.podcast_title || episode.podcast_id} 官方节目图`" />
        <div class="episode-copy"><p class="podcast-name">{{ episode.podcast_title || episode.podcast_id }}</p><h1>{{ episode.title }}</h1>
          <div class="episode-meta"><span v-if="episode.published_at">{{ episode.published_at.slice(0, 10) }}</span><span v-if="episode.duration_sec"><AppIcon name="clock" :size="15" />{{ Math.round(episode.duration_sec / 60) }} 分钟</span><span>{{ episode.status === 'INDEXED' ? '原文已就绪' : episode.status === 'FAILED' ? '处理未完成' : '原文生成中' }}</span></div>
          <p v-if="episode.description" class="episode-description">{{ episode.description }}</p><button v-if="episode.audio_url" class="button primary" @click="seek(0)"><AppIcon name="play" :size="17" />从头播放</button><p v-else class="muted">这集暂时没有可播放的音频。</p>
        </div>
      </header>
      <div class="section-heading transcript-heading"><h2>回到声音的原文。</h2><span>点击时间点，定位收听</span></div>
      <TranscriptViewer
        v-if="transcript"
        :segments="transcript.segments"
        :active-ms="activeMs"
        @seek="seek"
      />
      <p v-if="transcriptError" class="error-state" role="alert">
        转写加载失败：{{ transcriptError }} <button @click="followPosition">重试</button>
      </p>
      <p v-if="transcriptLoading" class="muted" role="status">转写加载中…</p>
      <nav v-if="transcript" class="row transcript-pagination" aria-label="转写分页">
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

<style scoped>
.back-link { display: inline-flex; align-items: center; gap: 8px; min-height: 44px; background: transparent; border: 0; padding-left: 0; font-size: 13px; color: var(--accent); margin-bottom: 20px; }
.back-link:hover { background: transparent; }
.back-link .app-icon { transform: rotate(180deg); }
.episode-overview { display: grid; grid-template-columns: 1fr; align-items: center; gap: 31px; padding-bottom: 31px; border-bottom: 1px solid var(--line); margin-bottom: 28px; }
.episode-overview.with-artwork { grid-template-columns: 230px minmax(0, 1fr); }
.episode-overview > img { width: 100%; aspect-ratio: 1.25; object-fit: cover; border-radius: 12px; }
.podcast-name { color: var(--muted); font-size: 12px; margin-bottom: 14px; }
.episode-copy h1 { font-size: clamp(28px, 2.7vw, 39px); line-height: 1.3; font-weight: 400; margin-bottom: 17px; }
.episode-meta { display: flex; align-items: center; gap: 17px; flex-wrap: wrap; color: var(--muted); font-size: 12px; margin-bottom: 20px; }
.episode-meta > span { display: inline-flex; align-items: center; gap: 7px; }
.episode-description { color: var(--muted); font-size: 15px; line-height: 1.85; }
.episode-copy > .button { min-height: 45px; }
.transcript-heading { margin-bottom: 19px; }
.transcript-heading h2 { font-size: 26px; margin: 0; }
.transcript-heading > span { font-size: 12px; color: var(--muted); }
.transcript-pagination { margin-top: 24px; }
.transcript-pagination > span { flex-basis: 100%; color: var(--muted); font-size: 13px; }
.transcript-pagination button { font-size: 13px; }
@media (max-width: 1100px) { .episode-overview.with-artwork { grid-template-columns: 185px minmax(0, 1fr); gap: 25px; }.episode-copy h1 { font-size: 31px; } }
@media (max-width: 760px) {
  .back-link { margin-bottom: 19px; }
  .episode-overview.with-artwork { grid-template-columns: 1fr; gap: 24px; }
  .episode-overview > img { max-width: 100%; aspect-ratio: 1.77; object-fit: contain; }
  .episode-copy h1 { font-size: 30px; }
  .podcast-name { font-size: 12px; }
  .episode-meta { gap: 12px; }
  .transcript-heading { align-items: start; flex-direction: column; gap: 9px; }
  .transcript-heading h2 { font-size: 26px; }
  .transcript-pagination { gap: 10px; }
}
</style>
