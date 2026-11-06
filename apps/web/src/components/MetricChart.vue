<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import * as echarts from "echarts";
import type { AdminStats } from "../api/types";

const props = defineProps<{ stats: AdminStats }>();
const container = ref<HTMLDivElement | null>(null);
let chart: echarts.ECharts | null = null;
let observer: ResizeObserver | undefined;

function render(stats: AdminStats) {
  if (!container.value) return;
  if (!chart) chart = echarts.init(container.value);
  chart.setOption({
    backgroundColor: "transparent",
    color: ["#cfe58f", "#8cb2a6", "#d5bc87", "#d6a28b", "#a4b394"],
    textStyle: { color: "#d5e4c1", fontFamily: "Segoe UI, Microsoft YaHei, sans-serif", fontSize: 12 },
    tooltip: { trigger: "item", backgroundColor: "#28371f", borderColor: "#67824b", textStyle: { color: "#eef6e0", fontSize: 13 } },
    legend: { bottom: 0, textStyle: { color: "#c9dcb1", fontSize: 12 }, formatter: (name: string) => `${name}  ${stats.processing_jobs[name] || 0}` },
    title: { text: "任务状态分布", textStyle: { fontSize: 16, color: "#e6eedb", fontWeight: 500 } },
    series: [
      {
        type: "pie",
        radius: ["40%", "65%"],
        center: ["50%", "48%"],
        label: { show: false },
        data: Object.entries(stats.processing_jobs).map(([name, value]) => ({ name, value })),
      },
    ],
  });
}

onMounted(() => {
  render(props.stats);
  if (typeof ResizeObserver !== "undefined" && container.value) {
    observer = new ResizeObserver(() => chart?.resize());
    observer.observe(container.value);
  }
});
watch(() => props.stats, (s) => render(s), { deep: true });
onBeforeUnmount(() => { observer?.disconnect(); chart?.dispose(); });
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
