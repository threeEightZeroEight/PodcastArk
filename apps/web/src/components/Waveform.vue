<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import WaveSurfer from "wavesurfer.js";

const props = defineProps<{ audioUrl?: string | null; startMs?: number }>();
const emit = defineEmits<{ (e: "time", ms: number): void }>();
const container = ref<HTMLDivElement | null>(null);
let ws: WaveSurfer | null = null;

function build(url: string) {
  ws?.destroy();
  if (!container.value) return;
  ws = WaveSurfer.create({
    container: container.value,
    height: 64,
    waveColor: "#cbd5e1",
    progressColor: "#2563eb",
  });
  ws.on("timeupdate", (t: number) => emit("time", t * 1000));
  ws.load(url);
}

onMounted(() => {
  if (props.audioUrl) build(props.audioUrl);
});
watch(
  () => props.audioUrl,
  (url) => {
    if (url) build(url);
  },
);
onBeforeUnmount(() => ws?.destroy());
</script>

<template>
  <div class="card">
    <div v-if="audioUrl" ref="container"></div>
    <p v-else class="muted">演示音频不可用（audio_url 为空）</p>
  </div>
</template>