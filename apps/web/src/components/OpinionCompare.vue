<script setup lang="ts">
import type { OpinionResponse } from "../api/types";

defineProps<{ data: OpinionResponse }>();

function fmt(ms: number): string {
  const s = Math.floor(ms / 1000);
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}
</script>

<template>
  <div class="card">
    <h3>观点对比：{{ data.topic_name }}</h3>
    <p v-if="data.insufficient_evidence" class="skip">
      证据不足（{{ data.insufficient_evidence_reason }}）
    </p>
    <div v-for="group in data.stances" :key="group.stance" class="stance">
      <strong>{{ group.stance }}</strong>
      <p class="muted">{{ group.summary }}</p>
      <ul>
        <li v-for="c in group.claims" :key="c.claim_id">
          {{ c.claim_text }}
          <span class="muted">（{{ c.episode_title }} {{ fmt(c.start_ms) }}，conf={{ c.confidence }}）</span>
        </li>
      </ul>
    </div>
  </div>
</template>

<style scoped>
h3 {
  margin: 0 0 8px;
  font-size: 16px;
}
.stance {
  border-left: 3px solid var(--accent);
  padding-left: 10px;
  margin: 10px 0;
}
</style>