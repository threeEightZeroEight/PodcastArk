<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import * as echarts from "echarts";
import type { TrendResponse } from "../api/types";

const props = defineProps<{ data: TrendResponse }>();
const container = ref<HTMLDivElement | null>(null);
let chart: echarts.ECharts | null = null;

function render(data: TrendResponse) {
  if (!container.value) return;
  if (!chart) chart = echarts.init(container.value);
  chart.setOption({
    tooltip: { trigger: "axis" },
    xAxis: { type: "category", data: data.points.map((p) => p.bucket) },
    yAxis: { type: "value" },
    series: [{ type: "bar", data: data.points.map((p) => p.count), itemStyle: { color: "#2563eb" } }],
  });
}

onMounted(() => render(props.data));
watch(() => props.data, (d) => render(d), { deep: true });
onBeforeUnmount(() => chart?.dispose());
</script>

<template>
  <div class="card">
    <div ref="container" class="trend"></div>
    <p class="muted">range={{ data.range }} · {{ data.points.length }} 个时间桶</p>
  </div>
</template>

<style scoped>
.trend {
  width: 100%;
  height: 300px;
}
</style>