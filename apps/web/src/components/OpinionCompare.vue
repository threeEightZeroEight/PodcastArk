<script setup lang="ts">
import type { OpinionResponse } from "../api/types";

defineProps<{ data: OpinionResponse }>();

function fmt(ms: number): string {
  const s = Math.floor(ms / 1000);
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}
</script>

<template>
  <div class="card opinion-panel">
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
h3 { margin: 0 0 15px; font-size: 25px; }
.stance { border-top: 1px solid var(--line); padding-top: 20px; margin-top: 20px; }
.stance > p, .stance li { font-size: 16px; line-height: 1.85; }
.stance .muted { font-size: 14px; }
blockquote { font: 400 18px/1.9 var(--font-reading); color: var(--fg); margin: 18px 0; padding: 20px 23px; background: var(--surface-soft); border-radius: 9px; }
.stance a { display: inline-flex; align-items: center; min-height: 44px; font: 400 14px/1.8 var(--font-reading); color: var(--accent); text-decoration: underline; text-decoration-color: var(--line-strong); text-underline-offset: 5px; }
summary { cursor: pointer; font-size: 14px; min-height: 44px; line-height: 1.85; padding-block: 10px; color: var(--muted); }
ul { padding-left: 22px; }
.stance li { margin-bottom: 21px; }
@media (max-width: 760px) { blockquote { padding: 17px; font-size: 17px; } h3 { font-size: 23px; } }
</style>
