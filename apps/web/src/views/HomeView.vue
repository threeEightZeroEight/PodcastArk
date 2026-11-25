<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { RouterLink } from "vue-router";
import AppIcon from "../components/AppIcon.vue";
import RecommendationSection from "../components/RecommendationSection.vue";
import { fetchEpisode, fetchEpisodes, fetchRecommendations } from "../api/client";
import { errorMessage } from "../api/errors";
import type { Episode, RecommendationResponse } from "../api/types";
import { useActivityStore } from "../stores/activity";
import { usePlayerStore } from "../stores/player";

const player = usePlayerStore();
const activity = useActivityStore();
const featured = ref<Episode | null>(null);
const featuredLoading = ref(true);
const featuredError = ref("");
const artwork = computed(() => featured.value?.cover_url || (featured.value?.podcast_id === "realpython"
  ? "/images/real-python-podcast.jpg" : undefined));
const featuredPlaying = computed(() => player.current?.episodeId === featured.value?.episode_id && player.wantsToPlay);
const today = new Intl.DateTimeFormat("zh-CN", { month: "long", day: "numeric", weekday: "long", timeZone: "Asia/Shanghai" }).format(new Date());
const suggestedInterests = ["Python", "人工智能", "数据科学", "开发工具"];

async function loadFeatured() {
  try {
    const latest = await fetchEpisodes({ limit: 1, status: "INDEXED" });
    if (latest.items[0]) featured.value = await fetchEpisode(latest.items[0].id);
  } catch (cause) { featuredError.value = errorMessage(cause); }
  finally { featuredLoading.value = false; }
}

function playFeatured() {
  const episode = featured.value;
  if (!episode?.audio_url) return;
  if (player.current?.episodeId === episode.episode_id) player.toggle();
  else player.playSegment({ episodeId: episode.episode_id, episodeTitle: episode.title,
    audioUrl: episode.audio_url, startMs: 0, podcastId: episode.podcast_id,
    podcastTitle: episode.podcast_title || undefined, coverUrl: episode.cover_url || undefined });
}

const data = ref<RecommendationResponse | null>(null);
const error = ref("");
const input = ref("");
const interests = ref<string[]>([]);
const loading = ref(false);
const storageNotice = ref("");
let request = 0;
const storageKey = "podcastark.interests.v1";

function normalize(values: string[]): string[] {
  return [...new Map(values.map((value) => [value.trim().toLocaleLowerCase(), value.trim()])).values()].filter(Boolean);
}

function save() {
  try { localStorage.setItem(storageKey, JSON.stringify(interests.value)); }
  catch { storageNotice.value = "当前浏览器无法保存兴趣，本次选择仍可使用。"; }
}

async function load(labels?: string[], useHistory = true) {
  const current = ++request;
  loading.value = true;
  error.value = "";
  try {
    const saved = labels?.length ? labels : undefined;
    const result = useHistory && activity.entries.length
      ? await fetchRecommendations(saved, activity.entries)
      : await fetchRecommendations(saved);
    if (current === request) data.value = result;
  } catch (cause) {
    if (current === request) {
      data.value = null;
      error.value = errorMessage(cause);
    }
  } finally {
    if (current === request) loading.value = false;
  }
}

function submit() {
  const labels = normalize(input.value.split(/[,，、;；\n]/));
  if (labels.length > 8 || labels.some((label) => label.length > 100)) {
    error.value = "最多选择 8 个兴趣，每个兴趣不超过 100 字。";
    return;
  }
  interests.value = labels;
  save();
  void load(labels);
}

function clear() {
  interests.value = [];
  input.value = "";
  save();
  void load();
}

function toggleInterest(label: string) {
  const labels = normalize(interests.value);
  const index = labels.findIndex(value => value.toLowerCase() === label.toLowerCase());
  if (index < 0) labels.push(label); else labels.splice(index, 1);
  input.value = labels.join("，");
  submit();
}

function selected(label: string) { return interests.value.some(value => value.toLowerCase() === label.toLowerCase()); }

watch(() => activity.entries, (entries) => {
  if (!entries.length) data.value = null;
  void load(interests.value);
});

onMounted(async () => {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(storageKey) || "[]");
    if (Array.isArray(stored) && stored.length <= 8
      && stored.every((item) => typeof item === "string" && item.length <= 100)) {
      interests.value = normalize(stored);
      input.value = interests.value.join("，");
    }
  } catch { storageNotice.value = "未能读取保存的兴趣，请重新选择。"; }
  void loadFeatured();
  await load(interests.value);
});
</script>

<template>
  <div class="home-view">
    <header class="home-intro"><div><h1>让好奇心，再多听一会儿。</h1><p>一个好问题，往往藏在下一段声音里。</p></div><time>{{ today }}</time></header>
    <article v-if="featured" class="featured-episode">
      <div class="featured-copy">
        <p class="featured-kicker">本期精选 / {{ featured.podcast_title || featured.podcast_id }}</p>
        <h2>{{ featured.title }}</h2>
        <p v-if="featured.description" class="featured-description">{{ featured.description }}</p>
        <div class="featured-meta"><span v-if="featured.published_at">{{ featured.published_at.slice(0, 10).replace(/-/g, '.') }}</span><span v-if="featured.duration_sec"><AppIcon name="clock" :size="14" />{{ Math.round(featured.duration_sec / 60) }} 分钟</span><span>附带原文</span></div>
        <div class="featured-actions"><button class="button primary" :disabled="!featured.audio_url" @click="playFeatured"><AppIcon :name="featuredPlaying ? 'pause' : 'play'" :size="19" />{{ featuredPlaying ? '暂停本集' : '播放本集' }}</button><RouterLink :to="`/episode/${featured.episode_id}`" class="button">阅读原文</RouterLink></div>
      </div>
      <div class="featured-artwork"><span class="sound-ring" aria-hidden="true"></span><img v-if="artwork" :src="artwork" :alt="`${featured.podcast_title || featured.podcast_id} 官方节目图`" /><span v-else class="artwork-wordmark" aria-hidden="true">PodcastArk</span></div>
    </article>
    <div v-else-if="featuredLoading" class="featured-placeholder" role="status">正在载入本期节目…</div>
    <div v-else-if="featuredError" class="error-state" role="alert">精选节目暂时不可用：{{ featuredError }}</div>
    <div v-else class="empty-state"><h2>从第一集节目开始。</h2><p>资料库中还没有已完成转写的单集。</p><RouterLink to="/episodes" class="button">浏览节目资料库</RouterLink></div>

    <section class="interest-section" aria-label="兴趣推荐">
      <div class="interest-pills"><span>跟着兴趣听</span><button :class="{ selected: !interests.length }" :aria-pressed="!interests.length" :disabled="loading" @click="clear">自动推荐</button><button v-for="label in suggestedInterests" :key="label" :class="{ selected: selected(label) }" :aria-pressed="selected(label)" :disabled="loading" @click="toggleInterest(label)">{{ label }}</button></div>
      <details class="interest-editor"><summary>自定义兴趣<AppIcon name="filter" :size="16" /></summary>
        <form @submit.prevent="submit"><label for="interests">你想听什么？</label><p class="muted">最多 8 个兴趣，用逗号分隔。兴趣仅保存在当前浏览器。</p><div class="row"><input id="interests" v-model="input" placeholder="例如 Python，数据分析，人工智能" /><button class="primary" :disabled="loading">按兴趣推荐</button><button type="button" :disabled="loading" @click="clear">清除兴趣</button></div><p v-if="interests.length" class="muted">当前兴趣：{{ interests.join("、") }}</p></form>
      </details><p v-if="storageNotice" class="muted">{{ storageNotice }}</p>
      <div v-if="activity.entries.length" class="history-controls"><span>使用当前浏览器的近期搜索和收听记录</span><button type="button" @click="activity.clear()">清除推荐历史</button></div>
    </section>
    <p v-if="loading" class="loading-state" role="status">正在寻找相关内容…</p>
    <div v-if="error" class="error-state" role="alert">
      <p>推荐暂时不可用：{{ error }}</p>
      <button :disabled="loading" @click="load(undefined, false)">先看最新上线</button>
    </div>
    <template v-if="data">
      <RecommendationSection
        v-for="section in data.sections"
        :key="section.type"
        :title="section.title"
        :items="section.type === 'LATEST_EPISODES' && featured ? section.items.filter(item => item.episode_id !== featured?.episode_id) : section.items"
      />
      <p v-if="data.sections.length === 0" class="empty-state">暂时没有相关推荐，可以换一组兴趣或浏览全部单集。</p>
    </template>
    <section class="question-links"><h2>从问题出发</h2><RouterLink :to="{ path: '/search', query: { q: 'Python memory management', mode: 'hybrid' } }">Python 如何管理内存？</RouterLink><RouterLink :to="{ path: '/search', query: { q: 'AI in open source', mode: 'hybrid' } }">AI 如何走进开源？</RouterLink><RouterLink :to="{ path: '/search', query: { q: 'Python security', mode: 'hybrid' } }">开发中的安全边界</RouterLink></section>
  </div>
</template>

<style scoped>
.home-intro { display: flex; align-items: end; justify-content: space-between; gap: 24px; margin-bottom: 25px; }
.home-intro h1 { font-size: 31px; line-height: 1.3; margin-bottom: 8px; }
.home-intro p { color: var(--muted); font-size: 14px; margin: 0; }
.home-intro time { color: var(--muted); font-size: 12px; white-space: nowrap; padding-bottom: 3px; }
.featured-episode { display: grid; grid-template-columns: 1.06fr 1fr; overflow: hidden; border: 1px solid var(--line); border-radius: 17px; background: linear-gradient(115deg, var(--surface-raised), var(--surface-soft)); min-width: 0; }
.featured-copy { padding: 25px 0 25px 31px; z-index: 1; }
.featured-kicker { color: var(--accent); font-size: 12px; margin-bottom: 15px; }
.featured-copy h2 { font-size: clamp(27px, 2.25vw, 32px); line-height: 1.25; margin-bottom: 15px; font-weight: 400; letter-spacing: -.6px; }
.featured-description { font-size: 14px; color: var(--muted); max-width: 43ch; margin-bottom: 15px; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.featured-meta { display: flex; align-items: center; flex-wrap: wrap; gap: 15px; color: var(--muted); font-size: 12px; }
.featured-meta > span { display: flex; align-items: center; gap: 6px; }
.featured-actions { display: flex; gap: 12px; flex-wrap: wrap; margin-top: 21px; }
.featured-actions .button { min-height: 46px; }
.featured-artwork { display: flex; align-items: center; justify-content: center; position: relative; isolation: isolate; padding: 25px 30px 25px 24px; min-width: 0; }
.featured-artwork img { width: 100%; max-width: 440px; aspect-ratio: 1.77; object-fit: contain; transform: rotate(-2deg); border-radius: 9px; box-shadow: 0 19px 35px var(--shadow); z-index: 1; }
.sound-ring { position: absolute; width: 300px; height: 300px; border: 1px solid color-mix(in srgb, var(--line-strong) 30%, transparent); border-radius: 50%; }
.sound-ring::before, .sound-ring::after { content: ""; position: absolute; inset: -24px; border: 1px solid color-mix(in srgb, var(--line-strong) 22%, transparent); border-radius: 50%; }
.sound-ring::after { inset: 24px; }
.artwork-wordmark { font: 36px var(--font-reading); color: var(--accent); }
.featured-placeholder { min-height: 300px; display: grid; place-items: center; color: var(--muted); border: 1px solid var(--line); border-radius: 17px; background: var(--surface); }
.interest-section { margin: 23px 0 24px; display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 10px 20px; }
.interest-pills { display: flex; gap: 9px; align-items: center; flex-wrap: wrap; }
.interest-pills > span { color: var(--muted); font-size: 12px; margin-right: 6px; }
.interest-pills button { background: transparent; border-radius: 25px; font-size: 13px; padding-inline: 17px; }
.interest-pills button.selected { background: var(--accent); border-color: var(--accent); color: var(--on-accent); font-weight: 650; }
.interest-editor { margin-top: 0; }
.interest-editor[open], .interest-section > .muted { grid-column: 1 / -1; }
.interest-editor summary { min-height: 44px; cursor: pointer; display: inline-flex; align-items: center; gap: 9px; color: var(--muted); font-size: 12px; list-style: none; }
.interest-editor summary::-webkit-details-marker { display: none; }
.interest-editor form { padding: 20px 22px; border: 1px solid var(--line); border-radius: 11px; margin-top: 5px; background: var(--surface); }
.interest-editor label { font-size: 16px; }
.interest-editor .muted { margin: 8px 0 14px; }
.interest-editor input { flex: 1; }
.history-controls { grid-column: 1 / -1; display: flex; flex-wrap: wrap; align-items: center; gap: 6px 12px; color: var(--muted); font-size: 12px; }
.history-controls button { font-size: inherit; }
.question-links { margin-top: 34px; padding-top: 20px; border-top: 1px solid var(--line); display: flex; gap: 24px; align-items: center; flex-wrap: wrap; }
.question-links h2 { font-family: var(--font-ui); font-size: 15px; margin: 0 auto 0 0; letter-spacing: 0; }
.question-links a { display: inline-flex; min-height: 44px; align-items: center; font-size: 13px; color: var(--accent); }
@media (max-width: 1100px) { .featured-copy { padding: 27px 0 27px 26px; }.featured-copy h2 { font-size: 29px; }.featured-artwork { padding: 20px; }.home-intro time { display: none; } }
@media (max-width: 760px) {
  .home-intro { margin-bottom: 23px; }
  .home-intro h1 { font-size: 28px; line-height: 1.45; }
  .home-intro p { font-size: 14px; line-height: 1.8; }
  .featured-episode { grid-template-columns: 1fr; border-radius: 14px; }
  .featured-copy { padding: 25px 23px 0; }
  .featured-kicker { font-size: 12px; margin-bottom: 13px; }
  .featured-copy h2 { font-size: 28px; line-height: 1.3; }
  .featured-description { font-size: 15px; line-height: 1.8; }
  .featured-meta { gap: 12px; font-size: 12px; }
  .featured-actions { margin-top: 19px; gap: 9px; }
  .featured-actions .button { padding-inline: 17px; }
  .featured-artwork { padding: 32px 27px 27px; overflow: hidden; }
  .featured-artwork img { max-width: 360px; }
  .sound-ring { width: 230px; height: 230px; }
  .interest-pills { gap: 7px; }
  .interest-section { grid-template-columns: 1fr; gap: 4px; }
  .interest-pills > span { width: 100%; margin-bottom: 5px; }
  .interest-pills button { font-size: 13px; padding-inline: 13px; }
  .interest-editor form { padding-inline: 16px; }
  .interest-editor input { width: 100%; flex-basis: 100%; }
  .question-links { gap: 6px 18px; margin-top: 27px; }
  .question-links h2 { flex-basis: 100%; margin-bottom: 9px; }
  .question-links a { font-size: 14px; }
}
</style>
