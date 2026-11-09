import { computed, ref } from "vue";
import { defineStore } from "pinia";
import { recordListen } from "../storage/history";

export interface NowPlaying {
  episodeId: string;
  episodeTitle: string;
  audioUrl: string;
  startMs: number;
  segmentId?: string;
  podcastId?: string;
  podcastTitle?: string;
  coverUrl?: string;
}

export const usePlayerStore = defineStore("player", () => {
  const current = ref<NowPlaying | null>(null);
  const playing = ref(false);
  const wantsToPlay = ref(false);
  const loading = ref(false);
  const currentTimeMs = ref(0);
  const durationMs = ref(0);
  const error = ref("");

  const hasTrack = computed(() => current.value !== null && !!current.value.audioUrl);

  function playSegment(payload: NowPlaying) {
    if (!payload.audioUrl) {
      error.value = "这集暂时没有可播放的音频。";
      return;
    }
    const changed = current.value?.audioUrl !== payload.audioUrl
      || current.value?.episodeId !== payload.episodeId;
    current.value = { ...payload, startMs: validTime(payload.startMs) };
    currentTimeMs.value = current.value.startMs;
    recordListen({
      episodeId: payload.episodeId,
      title: payload.episodeTitle,
      podcastTitle: payload.podcastTitle,
    });
    if (changed) {
      durationMs.value = 0;
      playing.value = false;
      loading.value = true;
    }
    error.value = "";
    wantsToPlay.value = true;
  }

  function validTime(ms: number): number {
    return Number.isFinite(ms) ? Math.max(0, ms) : 0;
  }

  function seekTo(ms: number) {
    if (!current.value) return;
    const startMs = validTime(ms);
    current.value = { ...current.value, startMs };
    currentTimeMs.value = startMs;
  }

  function toggle() {
    if (!hasTrack.value) return;
    error.value = "";
    wantsToPlay.value = !wantsToPlay.value;
  }

  function reportError(message: string) {
    error.value = message;
    wantsToPlay.value = false;
    playing.value = false;
    loading.value = false;
  }

  function clear() {
    current.value = null;
    playing.value = false;
    wantsToPlay.value = false;
    loading.value = false;
    currentTimeMs.value = 0;
    durationMs.value = 0;
    error.value = "";
  }

  return {
    current, playing, wantsToPlay, loading, currentTimeMs, durationMs, error,
    hasTrack, playSegment, seekTo, toggle, reportError, clear,
  };
});
