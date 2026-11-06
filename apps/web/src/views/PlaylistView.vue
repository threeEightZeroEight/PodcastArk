<script setup lang="ts">
import { ref } from "vue";
import PlaylistTimeline from "../components/PlaylistTimeline.vue";
import AppIcon from "../components/AppIcon.vue";
import { generatePlaylist } from "../api/client";
import { errorMessage } from "../api/errors";
import type { PlaylistResponse } from "../api/types";

const goal = ref("Python 编程实践");
const durationMin = ref(10);
const data = ref<PlaylistResponse | null>(null);
const error = ref("");
const loading = ref(false);

async function generate() {
  loading.value = true;
  error.value = "";
  try {
    data.value = await generatePlaylist({ goal: goal.value.trim(), duration_min: durationMin.value });
  } catch (cause) {
    error.value = errorMessage(cause);
    data.value = null;
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <div class="playlist-view"><header class="page-heading"><div><h1>安排一段，刚刚好的聆听。</h1><p>说说学习目标，再留出一小段时间。</p></div><AppIcon name="queue" :size="31" /></header>
    <form class="card playlist-form" @submit.prevent="generate"><div class="playlist-intent"><p>你的下一段声音</p><h2>从一个问题，<br>串起一组片段。</h2><span>依照目标与时长，从原文片段组织清单。</span></div><div class="playlist-fields"><label for="playlist-goal">这次想学什么？</label><input id="playlist-goal" v-model="goal" aria-label="学习目标" required placeholder="例如 Python 的内存管理" /><label for="playlist-duration">计划听多久？</label><div class="duration-field"><input id="playlist-duration" v-model.number="durationMin" aria-label="聆听时长" required type="number" min="1" step="1" /><span>分钟</span></div><button class="primary" type="submit" :disabled="loading"><AppIcon name="queue" :size="18" />{{ loading ? '生成中…' : '生成播放清单' }}</button></div></form>
    <p v-if="error" class="error-state" role="alert">{{ error }}</p>
    <p v-if="loading" class="loading-state" role="status">正在为这段时间寻找相关内容…</p>
    <PlaylistTimeline v-if="data" :data="data" />
  </div>
</template>

<style scoped>
.playlist-view { max-width: 1120px; }
.page-heading > .app-icon { color: #bbd19a; margin-bottom: 9px; }
.playlist-form { display: grid; grid-template-columns: 1fr 1.1fr; gap: 42px; padding: 34px; background: #222d1b; border-color: #53683b; margin-top: 29px; }
.playlist-intent { display: flex; flex-direction: column; justify-content: center; padding: 15px 25px 15px 8px; border-right: 1px solid #455a31; }
.playlist-intent > p { font-size: 12px; color: #cfdfb6; margin-bottom: 20px; }
.playlist-intent h2 { font-size: 34px; line-height: 1.5; font-weight: 400; margin-bottom: 22px; }
.playlist-intent > span { font-size: 14px; color: #bacda4; line-height: 1.9; max-width: 24ch; }
.playlist-fields { display: flex; flex-direction: column; gap: 11px; padding: 5px 0; }
.playlist-fields label { font-size: 14px; color: #d0e0b8; margin-top: 5px; }
.playlist-fields > input { width: 100%; min-height: 49px; margin-bottom: 10px; }
.duration-field { display: flex; align-items: center; gap: 13px; margin-bottom: 16px; font-size: 14px; color: #cfdfb8; }
.duration-field input { width: 125px; font-size: 17px; min-height: 49px; }
.playlist-fields > button { display: inline-flex; align-items: center; justify-content: center; gap: 10px; min-height: 48px; }
@media (max-width: 760px) { .page-heading > .app-icon { display: none; }.playlist-form { grid-template-columns: 1fr; gap: 25px; padding: 24px 20px; }.playlist-intent { border-right: 0; border-bottom: 1px solid #455a31; padding: 0 0 25px; }.playlist-intent h2 { font-size: 30px; margin-bottom: 13px; }.playlist-intent > span { font-size: 16px; max-width: 100%; }.playlist-fields label { font-size: 15px; } }
</style>
