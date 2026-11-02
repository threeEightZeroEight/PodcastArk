<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import Waveform from "../components/Waveform.vue";
import TranscriptViewer from "../components/TranscriptViewer.vue";
import { fetchEpisode, fetchTranscript } from "../api/client";
import type { Episode, TranscriptResponse } from "../api/types";
import { usePlayerStore } from "../stores/player";

const route = useRoute();
const router = useRouter();
const player = usePlayerStore();
const episode = ref<Episode | null>(null);
const transcript = ref<TranscriptResponse | null>(null);
const activeMs = ref(0);
const error = ref("");

const episodeId = computed(() => String(route.params.id || ""));

onMounted(async () => {
  try {
    episode.value = await fetchEpisode(episodeId.value);
    transcript.value = await fetchTranscript(episodeId.value);
  } catch (exc: any) {
    error.value = exc?.response?.data?.detail || String(exc?.message || exc);
  }
});

function seek(ms: number) {
  if (!episode.value) return;
  player.playSegment({
    episodeId: episodeId.value,
    episodeTitle: episode.value.title,
    audioUrl: episode.value.audio_url || "",
    startMs: ms,
  });
  activeMs.value = ms;
}
</script>

<template>
  <div>
    <button class="muted" style="border: none; background: none" @click="router.back()">← 返回</button>
    <p v-if="error" class="skip">{{ error }}</p>
    <template v-if="episode">
      <h2>{{ episode.title }}</h2>
      <p class="muted">
        {{ episode.podcast_title }} · 状态 {{ episode.status }} ·
        {{ episode.duration_sec ? Math.round(episode.duration_sec / 60) : "?" }} 分钟
      </p>
      <Waveform :audio-url="episode.audio_url" @time="(ms) => (activeMs = ms)" />
      <p class="muted">
        直接播放入口：<a href="#" @click.prevent="seek(0)">从头播放</a>
      </p>
      <TranscriptViewer
        v-if="transcript"
        :segments="transcript.segments"
        :active-ms="activeMs"
        @seek="seek"
      />
      <p v-else class="muted">转写加载中…</p>
    </template>
  </div>
</template>