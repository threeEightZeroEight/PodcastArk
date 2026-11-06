<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { RouterLink, RouterView, useRoute, useRouter } from "vue-router";
import AppIcon from "./components/AppIcon.vue";
import PlayerBar from "./components/PlayerBar.vue";
import { usePlayerStore } from "./stores/player";
import type { IconName } from "./ui/icons";

const route = useRoute();
const router = useRouter();
const player = usePlayerStore();
const menuOpen = ref(false);
const query = ref("");
const searchInput = ref<HTMLInputElement | null>(null);
const primaryNav = [
  { to: "/home", label: "为你发现", icon: "home" },
  { to: "/search", label: "搜索", icon: "search" },
  { to: "/episodes", label: "全部单集", icon: "library" },
  { to: "/explore", label: "知识探索", icon: "compass" },
] satisfies { to: string; label: string; icon: IconName }[];
const libraryNav = [
  { to: "/playlist/new", label: "播放清单", icon: "queue" },
  { to: "/discover", label: "发现播客", icon: "book" },
] satisfies { to: string; label: string; icon: IconName }[];
const pageLabel = computed(() => [...primaryNav, ...libraryNav].find(item => item.to === route.path)?.label
  || (route.name === "episode" ? "单集详情" : "数据中心"));

watch(() => route.query.q, value => { query.value = typeof value === "string" ? value : ""; }, { immediate: true });
watch(() => route.fullPath, () => { menuOpen.value = false; });

function search() {
  const q = query.value.trim();
  if (q) void router.push({ path: "/search", query: { q, mode: "hybrid" } });
}

function keydown(event: KeyboardEvent) {
  if (event.key === "Escape") menuOpen.value = false;
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    searchInput.value?.focus();
  }
}
onMounted(() => window.addEventListener("keydown", keydown));
onBeforeUnmount(() => window.removeEventListener("keydown", keydown));
</script>

<template>
  <div class="app" :class="{ 'has-player': player.current, 'sidebar-open': menuOpen }">
    <a class="skip-link" href="#main-content">跳到正文</a>
    <button v-if="menuOpen" class="nav-backdrop" aria-label="关闭导航" @click="menuOpen = false"></button>
    <aside id="app-sidebar" class="app-sidebar" aria-label="主导航">
      <RouterLink to="/home" class="app-brand" @click="menuOpen = false">
        <AppIcon name="brand" :size="32" />
        <span>播客方舟<small lang="en">PodcastArk</small></span>
      </RouterLink>
      <nav class="primary-nav">
        <RouterLink v-for="item in primaryNav" :key="item.to" :to="item.to" @click="menuOpen = false">
          <AppIcon :name="item.icon" /><span>{{ item.label }}</span>
        </RouterLink>
      </nav>
      <p class="nav-label">你的空间</p>
      <nav class="library-nav">
        <RouterLink v-for="item in libraryNav" :key="item.to" :to="item.to" @click="menuOpen = false">
          <AppIcon :name="item.icon" /><span>{{ item.label }}</span>
        </RouterLink>
      </nav>
      <div class="sidebar-footer">
        <div class="sidebar-note">
          <AppIcon name="book" :size="24" />
          <p>听见一个好问题。<br>找到它最初的出处。</p>
          <RouterLink to="/episodes" @click="menuOpen = false">打开单集资料库</RouterLink>
        </div>
        <RouterLink to="/admin/dashboard" class="admin-link" @click="menuOpen = false">
          <AppIcon name="settings" /><span>数据中心</span>
        </RouterLink>
      </div>
    </aside>
    <div class="app-workspace">
      <header class="workspace-topbar">
        <button class="icon-button menu-toggle" aria-label="展开导航" aria-controls="app-sidebar" :aria-expanded="menuOpen" @click="menuOpen = !menuOpen">
          <AppIcon :name="menuOpen ? 'close' : 'menu'" />
        </button>
        <form class="global-search" role="search" aria-label="全局搜索" @submit.prevent="search">
          <AppIcon name="search" :size="19" />
          <input ref="searchInput" v-model="query" type="search" maxlength="500" aria-label="全局搜索内容" placeholder="搜索节目、主题或一句话" />
          <kbd aria-hidden="true">Ctrl K</kbd>
          <button type="submit" class="sr-only" tabindex="-1">搜索</button>
        </form>
        <div class="workspace-location"><span>{{ pageLabel }}</span><span class="guest-avatar" aria-label="访客空间">访</span></div>
      </header>
      <main id="main-content" class="content" tabindex="-1"><RouterView /></main>
    </div>
    <PlayerBar />
  </div>
</template>
