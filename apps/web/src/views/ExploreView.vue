<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { RouterLink, useRoute, useRouter } from "vue-router";
import KnowledgeGraph from "../components/KnowledgeGraph.vue";
import OpinionCompare from "../components/OpinionCompare.vue";
import { fetchTopicConstellation, fetchTopicGraph, fetchTopicOpinions } from "../api/client";
import { errorMessage } from "../api/errors";
import type { GraphData, GraphNode, OpinionResponse } from "../api/types";

const route = useRoute();
const router = useRouter();
const constellation = ref<GraphData>();
const skyLoading = ref(true);
const skyError = ref("");
const topic = computed(() => constellation.value?.nodes.find(node => node.id === route.query.topic));
const sourcePanel = ref<HTMLElement>();
const sourceGraph = ref<GraphData>();
const sourceLoading = ref(false);
const sourceError = ref("");
const proposition = ref("");
const opinions = ref<OpinionResponse>();
const opinionLoading = ref(false);
const opinionError = ref("");
let sourceRequest = 0;
let opinionRequest = 0;

type Excerpt = GraphNode & { jump_url: string };
interface Source {
  id: string;
  title: string;
  episodes: { node: GraphNode; excerpts: Excerpt[] }[];
}

const sources = computed(() => {
  const data = sourceGraph.value;
  if (!data) return [];
  const nodes = new Map(data.nodes.map(node => [node.id, node]));
  const excerpts = new Map<string, Excerpt[]>();
  for (const edge of data.edges) {
    if (edge.type !== "FROM_EPISODE") continue;
    const excerpt = nodes.get(edge.source);
    if (!excerpt?.jump_url || !excerpt.label) continue;
    const list = excerpts.get(edge.target) ?? [];
    list.push({ ...excerpt, jump_url: excerpt.jump_url });
    excerpts.set(edge.target, list);
  }
  const podcasts = new Map<string, GraphNode>();
  for (const edge of data.edges) {
    if (edge.type !== "RELATED_TO") continue;
    const podcast = nodes.get(edge.target);
    if (podcast?.type === "PODCAST") podcasts.set(edge.source, podcast);
  }
  const byPodcast = new Map<string, Source>();
  for (const [episodeId, list] of excerpts) {
    const episode = nodes.get(episodeId);
    const podcast = podcasts.get(episodeId);
    if (episode?.type !== "EPISODE" || !podcast) continue;
    const source = byPodcast.get(podcast.id) ?? { id: podcast.id, title: podcast.label, episodes: [] };
    source.episodes.push({ node: episode, excerpts: list });
    byPodcast.set(podcast.id, source);
  }
  return [...byPodcast.values()];
});

async function loadSky() {
  skyLoading.value = true;
  skyError.value = "";
  try {
    constellation.value = await fetchTopicConstellation();
  } catch (cause) {
    skyError.value = errorMessage(cause);
  } finally {
    skyLoading.value = false;
  }
}

async function loadSources(id?: string) {
  const current = ++sourceRequest;
  sourceGraph.value = undefined;
  sourceError.value = "";
  sourceLoading.value = Boolean(id);
  if (!id) return;
  try {
    const result = await fetchTopicGraph(id, 2);
    if (current === sourceRequest) sourceGraph.value = result;
  } catch (cause) {
    if (current === sourceRequest) sourceError.value = errorMessage(cause);
  } finally {
    if (current === sourceRequest) sourceLoading.value = false;
  }
}

function selectTopic(id: string) {
  void router.push({ path: route.path, query: { ...route.query, topic: id || undefined } });
}

watch(() => topic.value?.id, (id) => {
  opinionRequest++;
  opinions.value = undefined;
  opinionError.value = "";
  opinionLoading.value = false;
  void loadSources(id);
});
onMounted(loadSky);

async function compare() {
  const id = topic.value?.id;
  const text = proposition.value.trim();
  if (!id || text.length < 5 || text.length > 300) {
    opinionError.value = "请输入 5–300 字的明确命题。";
    return;
  }
  const current = ++opinionRequest;
  opinions.value = undefined;
  opinionError.value = "";
  opinionLoading.value = true;
  try {
    const result = await fetchTopicOpinions(id, text);
    if (current === opinionRequest) opinions.value = result;
  } catch (cause) {
    if (current === opinionRequest) opinionError.value = errorMessage(cause);
  } finally {
    if (current === opinionRequest) opinionLoading.value = false;
  }
}

function timestamp(ms = 0) {
  const seconds = Math.floor(ms / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}
</script>

<template>
  <div class="explore-view">
    <header class="page-heading">
      <div><h1>沿着主题听下去。</h1><p>从星图出发，顺着共同讨论过的话题找到声音。</p></div>
    </header>
    <div v-if="skyLoading" class="sky-placeholder" role="status">正在绘制知识星图…</div>
    <div v-else-if="skyError" class="sky-placeholder" role="alert">{{ skyError }} <button type="button" @click="loadSky">重试</button></div>
    <KnowledgeGraph
      v-else-if="constellation?.nodes.length" :data="constellation" :selected-id="topic?.id ?? ''"
      @select="selectTopic" @show-sources="sourcePanel?.focus()"
    />
    <p v-else class="sky-placeholder">暂无已发布主题。</p>

    <section v-if="topic" :key="topic.id" ref="sourcePanel" class="card source-panel" aria-label="主题原文" tabindex="-1">
      <header class="source-heading">
        <div><p class="muted">关联节目与原文</p><h2>{{ topic.label }}</h2></div>
        <button type="button" @click="selectTopic('')">收起</button>
      </header>
      <p v-if="sourceLoading" class="muted" role="status">正在加载主题原文…</p>
      <p v-else-if="sourceError" class="error-state" role="alert">{{ sourceError }} <button type="button" @click="loadSources(topic.id)">重试</button></p>
      <p v-else-if="!sources.length" class="muted">这个主题暂时没有可回听的原文。</p>
      <details v-for="(source, index) in sources" :key="source.id" :open="index === 0">
        <summary>{{ source.title }}<span class="muted">{{ source.episodes.length }} 集原文</span></summary>
        <div class="source-episodes">
          <article v-for="episode in source.episodes" :key="episode.node.id">
            <h3>{{ episode.node.label }}</h3>
            <div v-for="excerpt in episode.excerpts" :key="excerpt.id" class="source-excerpt">
              <RouterLink :to="excerpt.jump_url" :aria-label="`从 ${timestamp(excerpt.start_ms)} 回听原文`">▶ {{ timestamp(excerpt.start_ms) }}</RouterLink>
              <p>{{ excerpt.label }}</p>
            </div>
          </article>
        </div>
      </details>
    </section>

    <template v-if="topic">
      <form class="card proposition-form" @submit.prevent="compare">
        <label for="proposition">围绕明确命题比较观点</label>
        <p class="muted">查看观点对应的原文证据，证据不足时会说明原因。</p>
        <div class="row">
          <input id="proposition" v-model="proposition" maxlength="300" placeholder="例如，改编电影应保留原著的叙事顺序" />
          <button class="primary" :disabled="opinionLoading">检索原文证据</button>
        </div>
      </form>
      <p v-if="opinionLoading" role="status">正在检索并核验引用…</p>
      <p v-if="opinionError" class="error-state" role="alert">{{ opinionError }}</p>
      <OpinionCompare v-if="opinions" :data="opinions" />
    </template>
  </div>
</template>

<style scoped>
.sky-placeholder { display: grid; place-content: center; gap: 12px; min-height: clamp(530px, 68vh, 760px); border-radius: 15px; background: #0c182a; color: #d3e7f0; text-align: center; padding: 24px; }
.source-panel { margin-top: 24px; }
.source-heading { display: flex; align-items: center; justify-content: space-between; gap: 14px; margin-bottom: 14px; }
.source-heading p { margin: 0 0 4px; font-size: 12px; }
.source-heading h2 { margin: 0; font-size: 26px; }
.source-heading button { flex: none; }
.source-panel details { border-top: 1px solid var(--line); }
.source-panel summary { cursor: pointer; padding: 12px 0; overflow-wrap: anywhere; }
.source-panel summary span { margin-left: 12px; font-size: 12px; }
.source-episodes { max-height: 26rem; overflow: auto; scrollbar-gutter: stable; padding: 0 8px 8px 0; }
.source-episodes article + article { border-top: 1px solid var(--line); padding-top: 12px; }
.source-episodes h3 { margin-bottom: 6px; font-size: 18px; }
.source-excerpt { display: flex; align-items: baseline; gap: 12px; padding-bottom: 10px; }
.source-excerpt a { flex: none; color: var(--accent); text-decoration: underline; text-underline-offset: 3px; font-size: 13px; }
.source-excerpt p { margin: 0; color: var(--muted); font-size: 14px; overflow-wrap: anywhere; }
.proposition-form { margin-top: 24px; padding: 24px; border-color: var(--accent-line); }
.proposition-form > label { font: 500 23px/1.4 var(--font-reading); }
.proposition-form .muted { font-size: 14px; line-height: 1.9; margin: 9px 0 15px; }
.proposition-form input { flex: 1; min-width: 0; }
@media (max-width: 760px) {
  .sky-placeholder { min-height: clamp(570px, 79vh, 670px); }
  .proposition-form { padding: 20px 17px; }
  .proposition-form input { flex-basis: 100%; width: 100%; }
}
</style>
