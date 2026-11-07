<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import * as echarts from "echarts";
import type { TrendResponse } from "../api/types";
import { dataColors, readChartTheme } from "../ui/chartTheme";

const props = defineProps<{ data: TrendResponse }>();
const container = ref<HTMLDivElement | null>(null);
let chart: echarts.ECharts | null = null;
let observer: ResizeObserver | undefined;

function render(data: TrendResponse) {
  if (!container.value) return;
  if (!chart) chart = echarts.init(container.value);
  const theme = readChartTheme(container.value);
  chart.setOption({
    backgroundColor: "transparent",
    textStyle: { color: theme.muted, fontFamily: theme.fontFamily, fontSize: 12 },
    grid: { left: 10, right: 15, top: 25, bottom: 8, containLabel: true },
    tooltip: { trigger: "axis", backgroundColor: theme.paper, borderColor: theme.border, textStyle: { color: theme.ink, fontSize: 13 } },
    xAxis: { type: "category", data: data.points.map((p) => p.bucket), axisLabel: { color: theme.muted, fontSize: 12 }, axisLine: { lineStyle: { color: theme.border } }, axisTick: { show: false } },
    yAxis: { type: "value", minInterval: 1, axisLabel: { color: theme.muted, fontSize: 12 }, splitLine: { lineStyle: { color: theme.grid } } },
    series: [{ type: "bar", data: data.points.map((p) => p.count), barMaxWidth: 36, itemStyle: { color: dataColors.olive, borderRadius: [3, 3, 0, 0] } }],
  });
}

onMounted(() => {
  render(props.data);
  if (typeof ResizeObserver !== "undefined" && container.value) {
    observer = new ResizeObserver(() => chart?.resize());
    observer.observe(container.value);
  }
});
watch(() => props.data, (d) => render(d), { deep: true });
onBeforeUnmount(() => { observer?.disconnect(); chart?.dispose(); });
</script>

<template>
  <div class="card">
    <h3>主题在时间里的回响。</h3>
    <div ref="container" class="trend"></div>
    <p class="muted">{{ data.range === 'week' ? '按周' : data.range === 'year' ? '按年' : '按月' }}查看，共 {{ data.points.length }} 个时间区间</p>
  </div>
</template>

<style scoped>
.trend {
  width: 100%;
  height: 300px;
}
h3 { font-size: 23px; margin: 0 0 14px; }
.muted { font-size: 12px; margin: 12px 0 0; }
</style>
