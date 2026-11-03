<script setup lang="ts">
import { RouterLink, RouterView } from "vue-router";
import PlayerBar from "./components/PlayerBar.vue";

const nav = [
  { to: "/home", label: "首页" },
  { to: "/search", label: "搜索" },
  { to: "/episodes", label: "全部集" },
  { to: "/discover", label: "发现" },
  { to: "/explore", label: "知识探索" },
  { to: "/playlist/new", label: "播放清单" },
  { to: "/admin/dashboard", label: "数据中心" },
];
</script>

<template>
  <div class="app">
    <header class="topbar">
      <div class="brand">播客方舟 <span>PodcastArk</span></div>
      <nav>
        <RouterLink v-for="item in nav" :key="item.to" :to="item.to">{{ item.label }}</RouterLink>
      </nav>
    </header>
    <main class="content">
      <RouterView />
    </main>
    <PlayerBar />
  </div>
</template>

<style scoped>
.topbar {
  display: flex;
  align-items: center;
  gap: 24px;
  padding: 12px 20px;
  background: #111827;
  color: #f9fafb;
}
.brand {
  font-weight: 700;
}
.brand span {
  color: #60a5fa;
  font-size: 12px;
}
nav {
  display: flex;
  gap: 16px;
}
nav a {
  color: #cbd5e1;
  text-decoration: none;
  font-size: 14px;
}
nav a.router-link-active {
  color: #fff;
  font-weight: 600;
}
.content {
  padding: 20px;
  max-width: 1100px;
  margin: 0 auto;
}
</style>