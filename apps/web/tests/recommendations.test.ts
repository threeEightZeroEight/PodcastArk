import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import { createPinia } from "pinia";
import HomeView from "../src/views/HomeView.vue";
import RecommendationSection from "../src/components/RecommendationSection.vue";
import { fetchEpisode, fetchEpisodes, fetchRecommendations } from "../src/api/client";
import { useActivityStore } from "../src/stores/activity";
import { usePlayerStore } from "../src/stores/player";

vi.mock("../src/api/client", () => ({ fetchRecommendations: vi.fn(), fetchEpisodes: vi.fn(), fetchEpisode: vi.fn() }));
const linkStub = { props: ["to"], template: '<a :href="typeof to === \'string\' ? to : \'#\'"><slot /></a>' };
function mountHome(pinia = createPinia()) {
  return mount(HomeView, { global: { plugins: [pinia], stubs: { RouterLink: linkStub } } });
}
beforeEach(() => {
  localStorage.clear();
  vi.mocked(fetchRecommendations).mockResolvedValue({ sections: [] });
  vi.mocked(fetchEpisodes).mockResolvedValue({ total: 0, count: 0, limit: 1, offset: 0, items: [] });
});
afterEach(() => vi.clearAllMocks());

it("shows eight recommendations per section after excluding the featured episode", async () => {
  const items = Array.from({ length: 10 }, (_, index) => ({
    item_type: "EPISODE" as const, episode_id: `episode-${index}`, title: `节目 ${index}`,
    reason: "最新上线", score: 0,
  }));
  vi.mocked(fetchEpisodes).mockResolvedValue({ total: 1, count: 1, limit: 1, offset: 0,
    items: [{ id: "episode-4", podcast_id: "pod", title: "节目 4", status: "INDEXED", has_summary: 1 }] });
  vi.mocked(fetchEpisode).mockResolvedValue({ episode_id: "episode-4", podcast_id: "pod",
    title: "节目 4", status: "INDEXED" });
  vi.mocked(fetchRecommendations).mockResolvedValue({ sections: [
    { type: "LATEST_EPISODES", title: "最新上线", items },
    { type: "HISTORY_MATCH", title: "根据历史推荐", items },
  ] });
  const wrapper = mountHome();
  await flushPromises();
  const sections = wrapper.findAll(".recommendation-section");
  expect(sections).toHaveLength(2);
  expect(sections[0].findAll(".episode-tile")).toHaveLength(8);
  expect(sections[0].findAll(".episode-tile h3").map(tile => tile.text()))
    .toEqual([0, 1, 2, 3, 5, 6, 7, 8].map(index => `节目 ${index}`));
  expect(sections[1].findAll(".episode-tile")).toHaveLength(8);
  wrapper.unmount();
});

it("saves anonymous interests, normalizes duplicates and restores them on return", async () => {
  const wrapper = mountHome();
  await flushPromises();
  expect(fetchRecommendations).toHaveBeenLastCalledWith(undefined);
  await wrapper.get("input").setValue("Python, python，数据分析");
  await wrapper.get("form").trigger("submit");
  await flushPromises();
  expect(fetchRecommendations).toHaveBeenLastCalledWith(["python", "数据分析"]);
  expect(JSON.parse(localStorage.getItem("podcastark.interests.v1")!)).toEqual(["python", "数据分析"]);
  wrapper.unmount();
  const returned = mountHome();
  await flushPromises();
  expect(fetchRecommendations).toHaveBeenLastCalledWith(["python", "数据分析"]);
  await returned.findAll("button").find((button) => button.text() === "清除兴趣")!.trigger("click");
  await flushPromises();
  expect(fetchRecommendations).toHaveBeenLastCalledWith(undefined);
  expect(JSON.parse(localStorage.getItem("podcastark.interests.v1")!)).toEqual([]);
  returned.unmount();
});

it("shows an unavailable recommendation explicitly and lets the user request latest episodes", async () => {
  localStorage.setItem("podcastark.interests.v1", '["Python"]');
  vi.mocked(fetchRecommendations).mockRejectedValueOnce(new Error("模型不可用"));
  const wrapper = mountHome();
  await flushPromises();
  expect(wrapper.get('[role="alert"]').text()).toContain("模型不可用");
  await wrapper.findAll("button").find((button) => button.text() === "先看最新上线")!.trigger("click");
  await flushPromises();
  expect(fetchRecommendations).toHaveBeenLastCalledWith(undefined);
  expect(JSON.parse(localStorage.getItem("podcastark.interests.v1")!)).toEqual(["Python"]);
  wrapper.unmount();
});

it("uses saved activity and refreshes discovery when a new listen is recorded", async () => {
  const activity = [{ kind: "search", query: "睡眠" },
    { kind: "listen", episode_id: "film-episode", position_ms: 65000 }];
  localStorage.setItem("podcastark.activity.v1", JSON.stringify(activity));
  vi.mocked(fetchRecommendations).mockResolvedValue({ sections: [{
    type: "HISTORY_MATCH", title: "根据你的搜索和收听推荐", items: [{
      item_type: "SEGMENT", episode_id: "another", segment_id: "s", title: "改善睡眠",
      reason: "与你最近搜索的睡眠相关", score: 0.8, jump_url: "/episode/another?t=65",
    }],
  }] });
  const pinia = createPinia();
  const wrapper = mountHome(pinia);
  await flushPromises();
  expect(fetchRecommendations).toHaveBeenLastCalledWith(undefined, activity);
  expect(wrapper.text()).toContain("改善睡眠");
  const listen = { kind: "listen", episode_id: "new-episode", position_ms: 10000 } as const;
  useActivityStore(pinia).record(listen);
  await flushPromises();
  expect(fetchRecommendations).toHaveBeenLastCalledWith(undefined, [listen, ...activity]);
  await wrapper.findAll("button").find(button => button.text() === "清除推荐历史")!.trigger("click");
  await flushPromises();
  expect(fetchRecommendations).toHaveBeenLastCalledWith(undefined);
  wrapper.unmount();
});

it("rejects oversized interests before sending the request", async () => {
  const wrapper = mountHome();
  await flushPromises();
  await wrapper.get("input").setValue(Array.from({ length: 9 }, (_, i) => `tag${i}`).join(","));
  await wrapper.get("form").trigger("submit");
  expect(fetchRecommendations).toHaveBeenCalledTimes(1);
  expect(wrapper.get('[role="alert"]').text()).toContain("最多选择 8");
  wrapper.unmount();
});

it("keeps a recommended segment timestamp in both navigation links", () => {
  const wrapper = mount(RecommendationSection, {
    props: { title: "相关片段", items: [{ item_type: "SEGMENT", episode_id: "ep", segment_id: "s",
      title: "内容", reason: "与你收听过的片段相关", score: 0.8, jump_url: "/episode/ep?t=65",
      cover_url: "https://example.test/episode-cover.jpg" }] },
    global: { plugins: [createPinia()], stubs: { RouterLink: linkStub } },
  });
  expect(wrapper.get("img").attributes("src")).toBe("https://example.test/episode-cover.jpg");
  expect(wrapper.text()).not.toContain("与你收听过的片段相关");
  expect(wrapper.findAll("a").every((a) => a.attributes("href") === "/episode/ep?t=65")).toBe(true);
});

it("loads a real featured episode and starts its audio without a sample fallback", async () => {
  vi.mocked(fetchEpisodes).mockResolvedValue({ total: 1, count: 1, limit: 1, offset: 0,
    items: [{ id: "ep", podcast_id: "realpython", title: "Memory Management", status: "INDEXED", has_summary: 1 }] });
  vi.mocked(fetchEpisode).mockResolvedValue({ episode_id: "ep", podcast_id: "realpython",
    title: "Memory Management", status: "INDEXED", audio_url: "https://example.test/memory.mp3" });
  const pinia = createPinia();
  const wrapper = mountHome(pinia);
  await flushPromises();
  expect(wrapper.get(".featured-episode h2").text()).toBe("Memory Management");
  expect(wrapper.get(".featured-artwork img").attributes("src")).toBe("/images/real-python-podcast.jpg");
  await wrapper.get(".featured-actions button").trigger("click");
  expect(usePlayerStore(pinia).current).toMatchObject({ episodeId: "ep", startMs: 0,
    audioUrl: "https://example.test/memory.mp3" });
  wrapper.unmount();
});

it("toggles a suggested interest using the same persisted recommendation flow", async () => {
  const wrapper = mountHome();
  await flushPromises();
  const python = () => wrapper.findAll(".interest-pills button").find(button => button.text() === "Python");
  await python()!.trigger("click");
  await flushPromises();
  expect(fetchRecommendations).toHaveBeenLastCalledWith(["Python"]);
  expect(python()!.attributes("aria-pressed")).toBe("true");
  await python()!.trigger("click");
  await flushPromises();
  expect(fetchRecommendations).toHaveBeenLastCalledWith(undefined);
  expect(JSON.parse(localStorage.getItem("podcastark.interests.v1")!)).toEqual([]);
  expect(wrapper.find(".featured-episode").exists()).toBe(false);
  wrapper.unmount();
});

it("plays a recommended segment at its actual timestamp", async () => {
  vi.mocked(fetchEpisode).mockResolvedValue({ episode_id: "ep", podcast_id: "pod", title: "原始节目",
    status: "INDEXED", audio_url: "https://example.test/segment.mp3" });
  const pinia = createPinia();
  const wrapper = mount(RecommendationSection, {
    props: { title: "相关片段", items: [{ item_type: "SEGMENT", episode_id: "ep", segment_id: "s",
      title: "相关内容", reason: "兴趣相关", score: .8, start_ms: 65000, jump_url: "/episode/ep?t=65" }] },
    global: { plugins: [pinia], stubs: { RouterLink: linkStub } },
  });
  await wrapper.get(".tile-play").trigger("click");
  await flushPromises();
  expect(usePlayerStore(pinia).current).toMatchObject({ episodeId: "ep", startMs: 65000 });
  wrapper.unmount();
});
