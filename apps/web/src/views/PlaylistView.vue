<script setup lang="ts">
import { ref } from "vue";
import PlaylistTimeline from "../components/PlaylistTimeline.vue";
import { generatePlaylist } from "../api/client";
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
  } catch (exc: any) {
    error.value = exc?.response?.data?.detail || String(exc?.message || exc);
    data.value = null;
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <div>
    <h2>播放清单</h2>
    <div class="card row">
      <input v-model="goal" placeholder="学习目标" style="flex: 1" />
      <input v-model.number="durationMin" type="number" min="1" style="width: 90px" />
      <span class="muted">分钟</span>
      <button class="primary" :disabled="loading" @click="generate">
        {{ loading ? "生成中…" : "生成" }}
      </button>
    </div>
    <p v-if="error" class="skip">{{ error }}</p>
    <PlaylistTimeline v-if="data" :data="data" />
  </div>
</template>