import { computed, ref } from "vue";
import { defineStore } from "pinia";

export interface NowPlaying {
  episodeId: string;
  episodeTitle: string;
  audioUrl: string;
  startMs: number;
  segmentId?: string;
}

/** 全局播放器状态：由 jump_url / 片段卡片驱动（seekTo + play）。 */
export const usePlayerStore = defineStore("player", () => {
  const current = ref<NowPlaying | null>(null);
  const playing = ref(false);

  const hasTrack = computed(() => current.value !== null && !!current.value.audioUrl);

  function playSegment(payload: NowPlaying) {
    current.value = payload;
    playing.value = true;
  }

  function toggle() {
    if (hasTrack.value) playing.value = !playing.value;
  }

  function clear() {
    current.value = null;
    playing.value = false;
  }

  return { current, playing, hasTrack, playSegment, toggle, clear };
});