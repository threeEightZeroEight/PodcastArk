import { createRouter, createWebHistory } from "vue-router";

const routes = [
  { path: "/", redirect: "/home" },
  { path: "/home", name: "home", component: () => import("../views/HomeView.vue") },
  { path: "/search", name: "search", component: () => import("../views/SearchView.vue") },
  { path: "/episodes", name: "episodes", component: () => import("../views/EpisodesView.vue") },
  { path: "/discover", name: "discover", component: () => import("../views/DiscoveryView.vue") },
  { path: "/episode/:id", name: "episode", component: () => import("../views/EpisodeView.vue") },
  { path: "/explore", name: "explore", component: () => import("../views/ExploreView.vue") },
  { path: "/playlist/:id", name: "playlist", component: () => import("../views/PlaylistView.vue") },
  {
    path: "/admin/dashboard",
    name: "admin",
    component: () => import("../views/AdminView.vue"),
  },
];

export const router = createRouter({
  history: createWebHistory(),
  routes,
});

export default router;