<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import * as echarts from "echarts";
import type { AdminStats } from "../api/types";
import { dataColors, readChartTheme } from "../ui/chartTheme";

const props = defineProps<{ stats: AdminStats }>();
const container = ref<HTMLDivElement | null>(null);
let chart: echarts.ECharts | null = null;
let observer: ResizeObserver | undefined;

function render(stats: AdminStats) {
  if (!container.value) return;
  if (!chart) chart = echarts.init(container.value);
  const theme = readChartTheme(container.value);
  chart.setOption({
    backgroundColor: "transparent",
    color: Object.values(dataColors),
    textStyle: { color: theme.muted, fontFamily: theme.fontFamily, fontSize: 12 },
    tooltip: { trigger: "item", backgroundColor: theme.paper, borderColor: theme.border, textStyle: { color: theme.ink, fontSize: 13 } },
    legend: { bottom: 0, textStyle: { color: theme.muted, fontSize: 12 }, formatter: (name: string) => `${name}  ${stats.processing_jobs[name] || 0}` },
    title: { text: "任务状态分布", textStyle: { fontSize: 16, color: theme.ink, fontWeight: 500 } },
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
