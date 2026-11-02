<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import cytoscape, { type Core } from "cytoscape";
import type { GraphData } from "../api/types";

const props = defineProps<{ data: GraphData }>();
const emit = defineEmits<{ (e: "select-topic", topicId: string): void }>();
const container = ref<HTMLDivElement | null>(null);
let cy: Core | null = null;

const COLOR: Record<string, string> = {
  TOPIC: "#2563eb",
  SEGMENT: "#94a3b8",
  EPISODE: "#10b981",
  PODCAST: "#f59e0b",
  CLAIM: "#ef4444",
};

function render(data: GraphData) {
  cy?.destroy();
  if (!container.value) return;
  cy = cytoscape({
    container: container.value,
    elements: [
      ...data.nodes.map((n) => ({
        data: { id: n.id, label: n.label, color: COLOR[n.type] || "#64748b", type: n.type },
      })),
      ...data.edges.map((e, i) => ({
        data: { id: `e${i}`, source: e.source, target: e.target },
      })),
    ],
    style: [
      {
        selector: "node",
        style: {
          label: "data(label)",
          "background-color": "data(color)",
          "font-size": "9px",
          width: "18px",
          height: "18px",
          color: "#0f172a",
          "text-wrap": "ellipsis",
          "text-max-width": "90px",
        },
      },
      { selector: "edge", style: { width: 1, "line-color": "#cbd5e1" } },
    ],
    layout: { name: "cose", animate: false },
  });
  cy.on("tap", "node", (evt: any) => {
    const d = evt.target.data();
    if (d.type === "TOPIC") emit("select-topic", d.id);
  });
}

onMounted(() => render(props.data));
watch(() => props.data, (d) => render(d), { deep: true });
onBeforeUnmount(() => cy?.destroy());
</script>

<template>
  <div class="card">
    <div ref="container" class="graph"></div>
    <p class="muted">
      {{ data.nodes.length }} 节点 / {{ data.edges.length }} 边（点击主题节点可切换）
    </p>
  </div>
</template>

<style scoped>
.graph {
  width: 100%;
  height: 420px;
}
</style>