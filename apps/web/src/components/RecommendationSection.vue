<script setup lang="ts">
import type { RecommendationItem } from "../api/types";
import EpisodeTile from "./EpisodeTile.vue";

defineProps<{ title: string; items: RecommendationItem[] }>();
</script>

<template>
  <section class="recommendation-section">
    <h3>{{ title }}</h3>
    <div class="episode-grid">
      <template v-for="item in items" :key="item.segment_id || item.episode_id || item.title">
        <EpisodeTile v-if="item.episode_id" :episode-id="item.episode_id" :title="item.title"
          :to="item.jump_url || undefined" :reason="item.reason" :start-ms="item.start_ms || 0"
          :caption="item.item_type === 'SEGMENT' ? '声音片段' : '完整单集'" />
        <article v-else class="card"><h4>{{ item.title }}</h4><p class="muted">{{ item.reason }}</p></article>
      </template>
    </div>
  </section>
</template>

<style scoped>
.recommendation-section { margin: 30px 0 38px; }
h3 { margin: 0 0 20px; font-size: 26px; }
.episode-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 29px 22px; }
@media (max-width: 1150px) { .episode-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
@media (max-width: 760px) { .episode-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 27px 15px; } h3 { font-size: 25px; } }
</style>
