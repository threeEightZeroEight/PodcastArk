<script setup lang="ts">
import type { RecommendationItem } from "../api/types";

defineProps<{ title: string; items: RecommendationItem[] }>();
</script>

<template>
  <section class="card">
    <h3>{{ title }}</h3>
    <div class="grid">
      <article v-for="item in items" :key="item.episode_id || item.segment_id || item.title" class="inner">
        <RouterLink v-if="item.episode_id" :to="`/episode/${item.episode_id}`">
          <strong>{{ item.title }}</strong>
        </RouterLink>
        <strong v-else>{{ item.title }}</strong>
        <p class="muted">理由：{{ item.reason }} · score={{ item.score }}</p>
        <a v-if="item.jump_url" :href="item.jump_url" class="muted">跳转</a>
      </article>
    </div>
  </section>
</template>

<style scoped>
h3 {
  margin: 0 0 10px;
  font-size: 16px;
}
.inner {
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 10px;
}
</style>