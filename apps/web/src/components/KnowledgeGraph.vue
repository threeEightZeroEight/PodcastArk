<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import cytoscape, { type Core, type NodeSingular } from "cytoscape";
import type { GraphData, GraphEdge, GraphNode } from "../api/types";
import { dataColors, readChartTheme } from "../ui/chartTheme";

const props = defineProps<{ data: GraphData }>();
const emit = defineEmits<{ (e: "select-topic", topicId: string): void; (e: "open-source", path: string): void }>();
const inspection = ref<{ kind: "node"; node: GraphNode } | { kind: "edge"; text: string } | null>(null);
const container = ref<HTMLDivElement | null>(null);
let cy: Core | null = null;
let observer: ResizeObserver | undefined;

const COLOR: Record<GraphNode["type"], string> = {
  TOPIC: dataColors.olive,
  SEGMENT: dataColors.slate,
  EPISODE: dataColors.teal,
  PODCAST: dataColors.ochre,
  CLAIM: dataColors.clay,
};
const LABEL: Record<GraphNode["type"], string> = { TOPIC: "主题", SEGMENT: "片段", EPISODE: "单集", PODCAST: "播客", CLAIM: "观点" };
const RELATION: Record<GraphEdge["type"], string> = { MENTIONS: "提及", RELATED_TO: "相关主题", SUPPORTS: "支持", OPPOSES: "反对", FROM_EPISODE: "来自单集" };
const nodeTypes = ["TOPIC", "PODCAST", "EPISODE", "SEGMENT", "CLAIM"] satisfies GraphNode["type"][];
const legend = computed(() => nodeTypes.map(type => ({ type, label: LABEL[type], color: COLOR[type],
  count: props.data.nodes.filter(node => node.type === type).length })).filter(item => item.count));

function openInspection() {
  const selected = inspection.value;
  if (selected?.kind !== "node") return;
  if (selected.node.type === "TOPIC") emit("select-topic", selected.node.id);
  else if (selected.node.jump_url) emit("open-source", selected.node.jump_url);
}

function render(data: GraphData) {
  cy?.destroy();
  inspection.value = null;
  if (!container.value) return;
  const theme = readChartTheme(container.value);
  cy = cytoscape({
    container: container.value,
    elements: [
      ...data.nodes.map((n) => ({
        data: { id: n.id, label: n.label, color: COLOR[n.type] || theme.muted, type: n.type, jump_url: n.jump_url },
      })),
      ...data.edges.map((e, i) => ({
        data: { id: `e${i}`, source: e.source, target: e.target, type: e.type, weight: e.weight },
      })),
    ],
    style: [
      {
        selector: "node",
        style: {
          label: "",
          "background-color": "data(color)",
          "font-size": "12px",
          "font-family": theme.fontFamily,
          width: "18px",
          height: "18px",
          color: theme.ink,
          "text-outline-color": theme.paper,
          "text-outline-width": 2,
          "text-valign": "bottom",
          "text-margin-y": 7,
          "text-wrap": "ellipsis",
          "text-max-width": "150px",
          "min-zoomed-font-size": 12,
        },
      },
      { selector: 'node[type="TOPIC"]', style: { label: "data(label)", width: 29, height: 29 } },
      { selector: 'node[type="PODCAST"]', style: { width: 25, height: 25 } },
      { selector: 'node[type="SEGMENT"]', style: { width: 12, height: 12 } },
      { selector: "node.hovered, node.inspected", style: { label: "data(label)", "border-width": 2, "border-color": theme.ink, "z-index": 10 } },
      { selector: "edge", style: { width: 1, "line-color": theme.border, opacity: .58 } },
      { selector: "edge.inspected", style: { width: 2, opacity: 1 } },
      { selector: ".dimmed", style: { opacity: .14 } },
    ],
    layout: { name: "concentric", animate: false, padding: 25, minNodeSpacing: 20,
      concentric: (node: NodeSingular) => node.data("type") === "TOPIC" ? 3 : node.data("type") === "PODCAST" ? 2 : node.data("type") === "EPISODE" ? 1 : 0,
      levelWidth: () => 1, avoidOverlap: true, nodeDimensionsIncludeLabels: false },
  });
  cy.on("mouseover", "node", evt => evt.target.addClass("hovered"));
  cy.on("mouseout", "node", evt => evt.target.removeClass("hovered"));
  cy.on("tap", "node", (evt) => {
    const node = data.nodes.find(item => item.id === evt.target.id());
    if (!node) return;
    inspection.value = { kind: "node", node };
    cy?.elements().removeClass("dimmed inspected");
    cy?.elements().not(evt.target.closedNeighborhood()).addClass("dimmed");
    evt.target.addClass("inspected");
  });
  cy.on("tap", "edge", (evt) => {
    const edge = data.edges.find((_item, index) => `e${index}` === evt.target.id());
    if (edge) {
      inspection.value = { kind: "edge", text: `${RELATION[edge.type]}${edge.weight == null ? "" : ` / 关联权重 ${edge.weight.toFixed(3)}`}` };
      cy?.elements().removeClass("dimmed inspected");
      cy?.elements().not(evt.target.union(evt.target.connectedNodes())).addClass("dimmed");
      evt.target.addClass("inspected");
    }
  });
  cy.on("tap", evt => {
    if (evt.target === cy) { inspection.value = null; cy?.elements().removeClass("dimmed inspected"); }
  });
}

onMounted(() => {
  render(props.data);
  if (typeof ResizeObserver !== "undefined" && container.value) {
    observer = new ResizeObserver(() => { cy?.resize(); cy?.fit(undefined, 25); });
    observer.observe(container.value);
  }
});
watch(() => props.data, (d) => render(d), { deep: true });
onBeforeUnmount(() => { observer?.disconnect(); cy?.destroy(); });
</script>

<template>
  <div class="card">
    <h3 class="graph-title">沿着主题，找到关联。</h3>
    <div class="graph-legend" aria-label="图谱节点类型"><span v-for="item in legend" :key="item.type"><i :style="{ background: item.color }"></i>{{ item.label }} {{ item.count }}</span></div>
    <div ref="container" class="graph" role="img" :aria-label="`主题关系图，共 ${data.nodes.length} 个节点`"></div>
    <p class="muted">
      {{ data.nodes.length }} 节点 / {{ data.edges.length }} 条关联。缩放查看，点选节点阅读内容。
    </p>
    <div v-if="inspection" class="graph-inspector" aria-live="polite"><template v-if="inspection.kind === 'node'"><p class="node-type">{{ LABEL[inspection.node.type] }}</p><p class="node-label">{{ inspection.node.label }}</p><button v-if="inspection.node.type === 'TOPIC' || inspection.node.jump_url" @click="openInspection">{{ inspection.node.type === 'TOPIC' ? '探索此主题' : '回听原文来源' }}</button></template><p v-else class="muted">{{ inspection.text }}</p></div>
  </div>
</template>

<style scoped>
.graph {
  width: 100%;
  height: 420px;
}
.graph-title { font-size: 23px; margin: 0 0 10px; }
.graph-legend { display: flex; flex-wrap: wrap; gap: 10px 17px; margin: 16px 0 0; color: var(--muted); font-size: 12px; }
.graph-legend > span { display: inline-flex; gap: 7px; align-items: center; }
.graph-legend i { width: 7px; height: 7px; border-radius: 50%; }
.graph-inspector { border-top: 1px solid var(--line); padding-top: 18px; margin-top: 19px; }
.node-type { font-size: 12px; color: var(--muted); margin-bottom: 7px; }
.node-label { font: 400 17px/1.85 var(--font-reading); color: var(--fg); margin-bottom: 14px; overflow-wrap: anywhere; }
.graph-inspector button { font-size: 13px; color: var(--accent); }
@media (max-width: 760px) { .graph { height: 360px; } }
</style>
