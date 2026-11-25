import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createMemoryHistory, createRouter, type Router } from "vue-router";
import { createPinia } from "pinia";
import SearchView from "../src/views/SearchView.vue";
import SegmentCard from "../src/components/SegmentCard.vue";
import { fetchPodcasts, fetchTopics, search, searchEpisodes } from "../src/api/client";
import type { SearchHit, SearchResponse } from "../src/api/types";

vi.mock("../src/api/client", () => ({ fetchPodcasts: vi.fn(), fetchTopics: vi.fn(), search: vi.fn(), searchEpisodes: vi.fn() }));
let wrapper: VueWrapper;
let router: Router;
const hit: SearchHit = { segment_id: "s", episode_id: "ep", podcast_id: "pod", episode_title: "Title",
  podcast_title: "Podcast", text: "Text", highlight: "Text", start_ms: 1000, end_ms: 2000,
  audio_url: "https://example.test/audio.mp3", jump_url: "/episode/ep?t=1", scores: {}, reason: "BM25" };
function response(label = "Text"): SearchResponse {
  return { query: "Python", mode: "keyword", total: 100, total_is_exact: true, result_window: null,
    page: 2, page_size: 20, has_next: true, took_ms: 1, items: [{ ...hit, text: label, highlight: label }] };
}
beforeEach(() => {
  localStorage.clear();
  vi.mocked(search).mockResolvedValue(response());
  vi.mocked(fetchPodcasts).mockResolvedValue({ items: [{ id: "pod", name: "Podcast" }], total: 1, limit: 100, offset: 0 });
  vi.mocked(fetchTopics).mockResolvedValue({ items: [{ id: "t", name: "Python" }], total: 1, limit: 100, offset: 0 });
  vi.mocked(searchEpisodes).mockResolvedValue({ query: "Python", mode: "metadata", total: 1, total_is_exact: true,
    page: 1, page_size: 20, has_next: false, took_ms: 1,
    items: [{ episode_id: "new", podcast_id: "pod", title: "尚未转写的节目", description: "简介", jump_url: "/episode/new" }] });
});
afterEach(() => { wrapper?.unmount(); vi.clearAllMocks(); });
async function open(path: string) {
  router = createRouter({ history: createMemoryHistory(), routes: [{ path: "/search", component: SearchView }] });
  await router.push(path);
  await router.isReady();
  wrapper = mount(SearchView, { global: { plugins: [router, createPinia()] } });
  await flushPromises();
}

it("restores filters from the URL and retains them while paging", async () => {
  await open("/search?q=Python&mode=keyword&page=2&podcast=pod&topic=t&from=2026-01-01");
  expect(search).toHaveBeenLastCalledWith(expect.objectContaining({ q: "Python", page: 2, podcast_id: "pod",
    topic_ids: ["t"], date_from: "2026-01-01" }));
  expect((wrapper.get('[aria-label="搜索内容"]').element as HTMLInputElement).value).toBe("Python");
  await wrapper.findAll("button").find((button) => button.text() === "下一页")!.trigger("click");
  await flushPromises();
  expect(router.currentRoute.value.query).toMatchObject({ q: "Python", page: "3", podcast: "pod", topic: "t" });
  expect(search).toHaveBeenLastCalledWith(expect.objectContaining({ page: 3, topic_ids: ["t"] }));
});

it("searches metadata separately and exposes pre-transcript episodes", async () => {
  await open("/search?q=Python&scope=metadata");
  expect(search).not.toHaveBeenCalled();
  expect(searchEpisodes).toHaveBeenCalledWith(expect.objectContaining({ q: "Python" }));
  expect(wrapper.text()).toContain("尚未转写的节目");
  expect(wrapper.get('[aria-label="检索方式"]').attributes("disabled")).toBeDefined();
});

it("offers an explicit keyword fallback when semantic search is unavailable", async () => {
  vi.mocked(search).mockRejectedValueOnce({ response: { data: { detail: "查询模型不可用" }, status: 501 } });
  await open("/search?q=Python&mode=semantic");
  expect(wrapper.get('[role="alert"]').text()).toContain("查询模型不可用");
  await wrapper.findAll("button").find((button) => button.text() === "改用关键词检索")!.trigger("click");
  await flushPromises();
  expect(search).toHaveBeenLastCalledWith(expect.objectContaining({ mode: "keyword", page: 1 }));
});

it("does not replace a newer search with a late response", async () => {
  let resolve: (value: SearchResponse) => void = () => {};
  vi.mocked(search).mockImplementationOnce(() => new Promise((done) => { resolve = done; }));
  vi.mocked(search).mockResolvedValueOnce(response("新结果"));
  await open("/search?q=old");
  await router.push("/search?q=new");
  await flushPromises();
  resolve(response("过期结果"));
  await flushPromises();
  expect(wrapper.text()).toContain("新结果");
  expect(wrapper.text()).not.toContain("过期结果");
  expect(localStorage.getItem("podcastark.activity.v1")).toBe('[{"kind":"search","query":"new"}]');
});

it("renders only emphasis markers, keeping source HTML inert", () => {
  wrapper = mount(SegmentCard, { props: { hit: { ...hit, highlight: '<img src=x onerror="bad()"><em>Python</em><script>bad()</script>' } },
    global: { plugins: [createPinia()], stubs: { RouterLink: true } } });
  expect(wrapper.find("img").exists()).toBe(false);
  expect(wrapper.find("script").exists()).toBe(false);
  expect(wrapper.get("em").text()).toBe("Python");
  expect(wrapper.text()).toContain('<img src=x onerror="bad()">');
});
