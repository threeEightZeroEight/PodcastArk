import { ref } from "vue";
import { defineStore } from "pinia";
import type { RecommendationActivity } from "../api/types";

const storageKey = "podcastark.activity.v1";
const maxEntries = 16;

function isActivity(value: unknown): value is RecommendationActivity {
  if (typeof value !== "object" || value === null || !("kind" in value)) return false;
  if (value.kind === "search") {
    return "query" in value && typeof value.query === "string"
      && value.query.trim().length > 0 && value.query.length <= 500;
  }
  return value.kind === "listen" && "episode_id" in value && "position_ms" in value
    && typeof value.episode_id === "string" && value.episode_id.trim().length > 0 && value.episode_id.length <= 64
    && typeof value.position_ms === "number" && Number.isInteger(value.position_ms)
    && value.position_ms >= 0 && value.position_ms <= 2_147_483_647;
}

function restore(): RecommendationActivity[] {
  try {
    const stored: unknown = JSON.parse(localStorage.getItem(storageKey) || "[]");
    return Array.isArray(stored) ? stored.slice(0, maxEntries).filter(isActivity) : [];
  } catch { return []; }
}

function identity(entry: RecommendationActivity): string {
  return entry.kind === "search" ? `search:${entry.query.toLowerCase()}` : `listen:${entry.episode_id}`;
}

export const useActivityStore = defineStore("activity", () => {
  const entries = ref(restore());

  function save(next: RecommendationActivity[]) {
    entries.value = next;
    try { localStorage.setItem(storageKey, JSON.stringify(next)); }
    catch { /* Keep history available for this session. */ }
  }

  function record(entry: RecommendationActivity) {
    if (!isActivity(entry)) return;
    const key = identity(entry);
    const latest = entries.value[0];
    if (entry.kind === "search" && latest && identity(latest) === key) return;
    save([entry, ...entries.value.filter(item => identity(item) !== key)].slice(0, maxEntries));
  }

  return { entries, record, clear: () => save([]) };
});
