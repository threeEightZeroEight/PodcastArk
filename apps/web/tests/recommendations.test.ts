import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import HomeView from "../src/views/HomeView.vue";
import RecommendationSection from "../src/components/RecommendationSection.vue";
import { fetchRecommendations } from "../src/api/client";

vi.mock("../src/api/client", () => ({ fetchRecommendations: vi.fn() }));
beforeEach(() => {
  localStorage.clear();
  vi.mocked(fetchRecommendations).mockResolvedValue({ sections: [] });
});
afterEach(() => vi.clearAllMocks());

it("saves anonymous interests, normalizes duplicates and restores them on return", async () => {
  const wrapper = mount(HomeView);
  await flushPromises();
  expect(fetchRecommendations).toHaveBeenLastCalledWith(undefined);
  await wrapper.get("input").setValue("Python, python，数据分析");
  await wrapper.get("form").trigger("submit");
  await flushPromises();
  expect(fetchRecommendations).toHaveBeenLastCalledWith(["python", "数据分析"]);
  expect(JSON.parse(localStorage.getItem("podcastark.interests.v1")!)).toEqual(["python", "数据分析"]);
  wrapper.unmount();
  const returned = mount(HomeView);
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
  const wrapper = mount(HomeView);
  await flushPromises();
  expect(wrapper.get('[role="alert"]').text()).toContain("模型不可用");
  await wrapper.findAll("button").find((button) => button.text() === "先看最新上线")!.trigger("click");
  await flushPromises();
  expect(fetchRecommendations).toHaveBeenLastCalledWith(undefined);
  expect(JSON.parse(localStorage.getItem("podcastark.interests.v1")!)).toEqual(["Python"]);
  wrapper.unmount();
});

it("rejects oversized interests before sending the request", async () => {
  const wrapper = mount(HomeView);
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
      title: "内容", reason: "兴趣相关", score: 0.8, jump_url: "/episode/ep?t=65" }] },
    global: { stubs: { RouterLink: { props: ["to"], template: '<a :href="to"><slot /></a>' } } },
  });
  expect(wrapper.findAll("a").every((a) => a.attributes("href") === "/episode/ep?t=65")).toBe(true);
});
