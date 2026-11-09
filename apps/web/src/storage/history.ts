const SEARCH_KEY = "podcastark.recentSearches.v1";
const LISTEN_KEY = "podcastark.recentListens.v1";
const MAX_ITEMS = 30;

export interface RecentSearch {
  query: string;
  at: number;
}

export interface RecentListen {
  episodeId: string;
  title: string;
  podcastTitle?: string;
  at: number;
}

function read<T>(key: string): T[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(key) || "[]");
    return Array.isArray(value) ? (value as T[]) : [];
  } catch {
    return [];
  }
}

function write<T>(key: string, items: T[]): void {
  try {
    localStorage.setItem(key, JSON.stringify(items.slice(0, MAX_ITEMS)));
  } catch {
    // localStorage 不可用时静默降级：本次推荐仍可用，只是不持久化。
  }
}

export function recordSearch(query: string): void {
  const text = query.trim();
  if (!text) return;
  const key = text.toLocaleLowerCase();
  const items = read<RecentSearch>(SEARCH_KEY)
    .filter((item) => item.query.toLocaleLowerCase() !== key);
  items.unshift({ query: text, at: Date.now() });
  write(SEARCH_KEY, items);
}

export function recentSearchTerms(limit = 5): string[] {
  return read<RecentSearch>(SEARCH_KEY)
    .filter((item) => typeof item.query === "string" && item.query.trim())
    .slice(0, limit)
    .map((item) => item.query);
}

export function recordListen(item: Omit<RecentListen, "at">): void {
  if (!item.episodeId) return;
  const items = read<RecentListen>(LISTEN_KEY)
    .filter((value) => value.episodeId !== item.episodeId);
  items.unshift({ ...item, at: Date.now() });
  write(LISTEN_KEY, items);
}

export function recentListens(limit = 5): RecentListen[] {
  return read<RecentListen>(LISTEN_KEY)
    .filter((item) => typeof item.episodeId === "string" && item.episodeId)
    .slice(0, limit);
}