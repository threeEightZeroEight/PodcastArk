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
    <p v-if="data.proposition">命题：{{ data.proposition }}</p>
    <p v-if="data.insufficient_evidence" class="skip" role="status">
      证据不足：{{ data.insufficient_evidence_detail || data.insufficient_evidence_reason }}
    </p>
    <div v-for="group in data.stances" :key="group.stance" class="stance">
      <strong>{{ group.stance }}</strong>
      <p class="muted">{{ group.summary }}</p>
      <ul>
        <li v-for="c in group.claims" :key="c.claim_id">
          {{ c.claim_text }}
          <blockquote>{{ c.evidence_text }}</blockquote>
          <RouterLink :to="c.jump_url">{{ c.episode_title }} · {{ fmt(c.start_ms) }}–{{ fmt(c.end_ms) }} · 回听原文</RouterLink>
        </li>
      </ul>
    </div>
    <details v-if="data.candidate_evidence?.length" open>
      <summary>已核验原文的候选证据（{{ data.candidate_evidence.length }} 条，尚未判定立场的内容不归入正反方）</summary>
      <article v-for="item in data.candidate_evidence" :key="item.claim_id" class="stance">
        <p>{{ item.claim_text }}</p><blockquote>{{ item.evidence_text }}</blockquote>
        <RouterLink :to="item.jump_url">{{ item.episode_title }} · {{ fmt(item.start_ms) }} · 回听来源</RouterLink>
      </article>
    </details>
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
