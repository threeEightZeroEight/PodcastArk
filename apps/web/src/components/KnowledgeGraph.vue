<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import type { GraphData } from "../api/types";
import { layoutConstellation } from "./constellationLayout";

const props = defineProps<{ data: GraphData; selectedId: string }>();
const emit = defineEmits<{ select: [id: string]; showSources: [] }>();
const sky = ref<HTMLElement>();
const narrow = ref(false);
let observer: ResizeObserver | undefined;

onMounted(() => {
  if (!sky.value || typeof ResizeObserver === "undefined") return;
  observer = new ResizeObserver(([entry]) => { narrow.value = entry.contentRect.width < 620; });
  observer.observe(sky.value);
});
onUnmounted(() => observer?.disconnect());

const positions = computed(() => narrow.value
  ? layoutConstellation(props.data, 500, 620)
  : layoutConstellation(props.data, 1100, 560));
const links = computed(() => props.data.edges.flatMap(({ source, target }) => {
  const a = positions.value.get(source);
  const b = positions.value.get(target);
  return a && b ? [{ source, target, a, b }] : [];
}));
const neighbors = computed(() => {
  const ids = new Set([props.selectedId]);
  for (const { source, target } of links.value) {
    if (source === props.selectedId) ids.add(target);
    if (target === props.selectedId) ids.add(source);
  }
  return ids;
});
const stars = computed(() => {
  const peak = Math.max(1, ...props.data.nodes.map(node => node.score ?? 0));
  return props.data.nodes.flatMap(node => {
    const point = positions.value.get(node.id);
    const size = 5 + 4 * Math.sqrt((node.score ?? 0) / peak);
    return point ? [{ ...node, ...point, size }] : [];
  });
});
const dust = Array.from({ length: 124 }, (_, i) => ({
  x: `${(i * 61.8034 + 9.2) % 100}%`,
  y: `${(i * 43.4623 + i * i * 0.716 + 2.1) % 100}%`,
  r: i % 11 === 0 ? 1.1 : 0.55,
  opacity: 0.13 + (i % 5) * 0.055,
}));
</script>

<template>
  <section class="constellation" aria-label="知识星图">
    <header class="sky-heading">
      <h2>知识星图</h2>
      <span>{{ stars.length }} 个主题</span>
    </header>
    <div ref="sky" class="sky">
      <svg class="sky-lines" aria-hidden="true">
        <circle v-for="(star, i) in dust" :key="i" :cx="star.x" :cy="star.y" :r="star.r" :opacity="star.opacity" />
        <line
          v-for="{ source, target, a, b } in links" :key="`${source}:${target}`"
          :x1="`${a.x}%`" :y1="`${a.y}%`" :x2="`${b.x}%`" :y2="`${b.y}%`"
          :class="{ lit: source === selectedId || target === selectedId, dim: selectedId && source !== selectedId && target !== selectedId }"
        />
      </svg>
      <button
        v-for="star in stars" :key="star.id" type="button" class="topic-star"
        :style="{ left: `${star.x}%`, top: `${star.y}%`, '--star-size': `${star.size}px` }"
        :class="{ neighbor: neighbors.has(star.id), dim: selectedId && !neighbors.has(star.id), bright: star.size > 8, 'label-right': star.x < 17, 'label-left': star.x > 83 }"
        :aria-pressed="selectedId === star.id" :aria-label="star.label"
        @click="emit('select', selectedId === star.id ? '' : star.id)"
      >
        <span class="star-core" aria-hidden="true"></span>
        <span class="star-label" aria-hidden="true">{{ star.label }}</span>
      </button>
    </div>
    <footer class="sky-footer">
      <span><span class="sky-key" aria-hidden="true"></span>每颗星是一个主题，点亮它查看节目和原文。</span>
      <button v-if="selectedId" type="button" class="sky-sources" @click="emit('showSources')">查看原文 ↓</button>
    </footer>
  </section>
</template>

<style scoped>
.constellation {
  min-width: 0;
  position: relative;
  isolation: isolate;
  display: flex;
  flex-direction: column;
  height: clamp(530px, 68vh, 760px);
  overflow: hidden;
  border: 1px solid #23364d;
  border-radius: 15px;
  background:
    radial-gradient(ellipse at 22% 65%, #1e405a63, transparent 56%),
    radial-gradient(ellipse at 79% 16%, #25365254, transparent 47%),
    linear-gradient(160deg, #0c1426, #0b1b2d 57%, #0c1425);
  color: #d8e8ee;
  box-shadow: 0 12px 26px #191d2e25;
}
.sky-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 21px 26px 0; }
.sky-heading h2 { margin: 0; font-size: 20px; letter-spacing: .08em; }
.sky-heading > span, .sky-footer { color: #b1c6d4; font-size: 12px; letter-spacing: .07em; }
.sky { flex: 1; min-height: 0; position: relative; }
.sky-lines { position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; pointer-events: none; }
.sky-lines circle { fill: #9bcadf; }
.sky-lines line { stroke: #a1ccd9; stroke-width: 1; opacity: .59; transition: opacity .22s, stroke .22s; }
.sky-lines line.lit { opacity: .98; stroke: #f7ca83; stroke-width: 1.4; }
.sky-lines line.dim { opacity: .23; }
.sky .topic-star {
  position: absolute;
  display: grid;
  place-items: center;
  width: 38px;
  height: 38px;
  min-height: 0;
  padding: 0;
  border: 0;
  border-radius: 50%;
  transform: translate(-50%, -50%);
  background: transparent;
  color: #c7f1ff;
}
.sky .topic-star:hover { background: transparent; z-index: 3; }
.topic-star:focus-visible { z-index: 3; outline: 1px solid #c8e6ef; outline-offset: -6px; }
.topic-star[aria-pressed="true"] { z-index: 2; color: #ffd895; }
.topic-star.neighbor:not([aria-pressed="true"]) { color: #f6dcb4; }
.star-core {
  display: block;
  position: relative;
  width: var(--star-size);
  height: var(--star-size);
  border-radius: 50%;
  background: #effdff;
  box-shadow: 0 0 7px 1px currentColor, 0 0 24px 2px currentColor;
  transition: opacity .22s, scale .2s;
}
.topic-star.dim .star-core { opacity: .48; }
.topic-star:is(:hover, :focus-visible, [aria-pressed="true"]) .star-core { scale: 1.4; opacity: 1; }
.topic-star[aria-pressed="true"] .star-core { background: #fff0d2; }
.bright .star-core::before, .bright .star-core::after {
  content: "";
  position: absolute;
  inset: 50% auto auto 50%;
  width: 260%;
  height: 1px;
  transform: translate(-50%, -50%);
  background: linear-gradient(90deg, transparent, currentColor, transparent);
}
.bright .star-core::after { transform: translate(-50%, -50%) rotate(90deg); }
.star-label {
  display: none;
  pointer-events: none;
  position: absolute;
  top: 36px;
  left: 50%;
  transform: translateX(-50%);
  max-width: min(230px, 64vw);
  width: max-content;
  padding: 4px 9px;
  border: 1px solid #54788d;
  border-radius: 5px;
  background: #0c1a2a;
  color: #eef9ff;
  font-size: 12px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}
.topic-star:is(:hover, :focus-visible, [aria-pressed="true"]) .star-label { display: block; }
.topic-star[aria-pressed="true"] .star-label { color: #ffe3ae; border-color: #ac8c5b; }
.label-right .star-label { left: 12px; transform: none; }
.label-left .star-label { left: auto; right: 12px; transform: none; }
.sky-footer { display: flex; align-items: center; justify-content: space-between; gap: 10px; min-height: 50px; padding: 6px 26px; }
.sky-footer > span { display: flex; align-items: center; gap: 9px; }
.sky-key { width: 6px; height: 6px; border-radius: 50%; background: #d4eef9; box-shadow: 0 0 7px #b1e6ff; }
.sky-footer .sky-sources { min-height: 36px; padding: 5px 9px; white-space: nowrap; color: #ffe3ae; background: #1c293a; border-color: #75634d; }
.sky-footer .sky-sources:hover { background: #2c3744; }
.sky-sources:focus-visible { outline-color: #ffe3ae; }
@media (max-width: 760px) {
  .constellation { height: clamp(570px, 79vh, 670px); border-radius: 11px; }
  .sky-heading { padding-inline: 16px; }
  .sky-footer { padding-inline: 16px; letter-spacing: 0; }
}
</style>
