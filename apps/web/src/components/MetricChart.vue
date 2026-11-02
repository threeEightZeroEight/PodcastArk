<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import * as echarts from "echarts";
import type { AdminStats } from "../api/types";

const props = defineProps<{ stats: AdminStats }>();
const container = ref<HTMLDivElement | null>(null);
let chart: echarts.ECharts | null = null;

function render(stats: AdminStats) {
  if (!container.value) return;
  if (!chart) chart = echarts.init(container.value);
  chart.setOption({
    tooltip: { trigger: "item" },
    legend: { bottom: 0 },
    series: [
      {
        type: "pie",
        radius: ["40%", "70%"],
        data: [
          { name: "podcasts", value: stats.podcasts },
          { name: "episodes", value: stats.episodes },
          { name: "segments", value: stats.segments },
          { name: "indexed", value: stats.indexed_segments },
        ],
      },
    ],
  });
}

onMounted(() => render(props.stats));
watch(() => props.stats, (s) => render(s), { deep: true });
onBeforeUnmount(() => chart?.dispose());
</script>

<template>
  <div class="card">
    <div ref="container" class="metric"></div>
  </div>
</template>

<style scoped>
.metric {
  width: 100%;
  height: 280px;
}
</style>