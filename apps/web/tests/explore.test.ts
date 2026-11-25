import { beforeEach, afterEach, expect, it, vi } from "vitest";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createRouter, createMemoryHistory, RouterView } from "vue-router";
import ExploreView from "../src/views/ExploreView.vue";
import { fetchTopicConstellation, fetchTopicGraph, fetchTopicOpinions } from "../src/api/client";
import type { GraphData, OpinionResponse } from "../src/api/types";

vi.mock("../src/api/client", () => ({ fetchTopicConstellation: vi.fn(), fetchTopicGraph: vi.fn(), fetchTopicOpinions: vi.fn() }));
let wrapper: VueWrapper;
const constellation: GraphData = {
  nodes: [
    { id: "t1", label: "Python", type: "TOPIC" },
    { id: "t2", label: "Data", type: "TOPIC" },
    { id: "t3", label: "影视评论", type: "TOPIC" },
  ],
  edges: [{ source: "t1", target: "t2", type: "RELATED_TO" }],
};
const evidence: OpinionResponse = {
  topic_id: "t1", topic_name: "Python", proposition: "Python is maintainable", insufficient_evidence: true,
  insufficient_evidence_detail: "仅有一个播客来源", stances: [], candidate_evidence: [{
    claim_id: "c", claim_text: "A claim", evidence_text: "This is the literal source quotation.", segment_id: "s",
    episode_id: "ep", podcast_id: "pod", episode_title: "原始节目", start_ms: 65000, end_ms: 70000,
    jump_url: "/episode/ep?t=65", confidence: 0.5,
  }],
};
beforeEach(() => {
  vi.mocked(fetchTopicConstellation).mockResolvedValue(constellation);
  vi.mocked(fetchTopicGraph).mockResolvedValue({ nodes: [], edges: [] });
  vi.mocked(fetchTopicOpinions).mockResolvedValue(evidence);
});
afterEach(() => { wrapper?.unmount(); vi.clearAllMocks(); });
async function open(path = "/explore?topic=t1") {
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: "/explore", component: ExploreView }, { path: "/episode/:id", component: { template: "<div />" } },
  ] });
  await router.push(path); await router.isReady();
  wrapper = mount(ExploreView, { global: { plugins: [router] } });
  await flushPromises();
  return router;
}

it("opens a linked star and requests comparison only for a submitted proposition", async () => {
  await open();
  expect(wrapper.get('[aria-label="Python"]').attributes("aria-pressed")).toBe("true");
  expect(fetchTopicOpinions).not.toHaveBeenCalled();
  await wrapper.get("#proposition").setValue("Python is maintainable");
  await wrapper.get("form").trigger("submit");
  await flushPromises();
  expect(fetchTopicOpinions).toHaveBeenCalledWith("t1", "Python is maintainable");
  expect(wrapper.text()).toContain("仅有一个播客来源");
  expect(wrapper.get("blockquote").text()).toBe("This is the literal source quotation.");
  expect(wrapper.findAll("a").some((link) => link.attributes("href") === "/episode/ep?t=65")).toBe(true);
});

it("discards evidence from a topic that has been replaced", async () => {
  let resolve: (value: OpinionResponse) => void = () => {};
  vi.mocked(fetchTopicOpinions).mockImplementationOnce(() => new Promise((done) => { resolve = done; }));
  const router = await open();
  await wrapper.get("#proposition").setValue("Python is maintainable");
  await wrapper.get("form").trigger("submit");
  await router.push("/explore?topic=t2");
  await flushPromises();
  resolve(evidence); await flushPromises();
  expect(wrapper.find("blockquote").exists()).toBe(false);
});

it("requires an explicit proposition before contacting the classifier", async () => {
  await open();
  await wrapper.get("#proposition").setValue("短");
  await wrapper.get("form").trigger("submit");
  expect(fetchTopicOpinions).not.toHaveBeenCalled();
  expect(wrapper.get('[role="alert"]').text()).toContain("5–300");
});

it("draws all published topics together and only loads sources after a star is selected", async () => {
  const router = await open("/explore");
  expect(router.currentRoute.value.fullPath).toBe("/explore");
  const sky = wrapper.get('[aria-label="知识星图"]');
  expect(sky.findAll(".topic-star").map(button => button.attributes("aria-label"))).toEqual(["Python", "Data", "影视评论"]);
  expect(sky.findAll("line")).toHaveLength(1);
  expect(wrapper.find('[aria-label="主题目录"]').exists()).toBe(false);
  expect(wrapper.find("#trend-range").exists()).toBe(false);
  expect(fetchTopicGraph).not.toHaveBeenCalled();
  const position = sky.get('[aria-label="Data"]').attributes("style");
  await sky.get('[aria-label="Data"]').trigger("click");
  await flushPromises();
  expect(router.currentRoute.value.fullPath).toBe("/explore?topic=t2");
  expect(fetchTopicGraph).toHaveBeenCalledExactlyOnceWith("t2", 2);
  expect(sky.get('[aria-label="Data"]').attributes("style")).toBe(position);
  expect(sky.findAll(".topic-star")).toHaveLength(3);
  expect(sky.get(".sky-sources").text()).toContain("查看原文");
  expect(sky.get("line").classes()).toContain("lit");
  await sky.get('[aria-label="Data"]').trigger("click");
  await flushPromises();
  expect(router.currentRoute.value.fullPath).toBe("/explore");
  expect(wrapper.find('[aria-label="主题原文"]').exists()).toBe(false);
});

it("opens the overview when a link points to an older release", async () => {
  await open("/explore?topic=retired");
  expect(fetchTopicGraph).not.toHaveBeenCalled();
  const sky = wrapper.get('[aria-label="知识星图"]');
  expect(sky.findAll(".topic-star")).toHaveLength(3);
  expect(sky.find('[aria-pressed="true"]').exists()).toBe(false);
});

it("keeps all stars visible while showing the selected topic's sources at their timestamps", async () => {
  vi.mocked(fetchTopicGraph).mockResolvedValueOnce({
    nodes: [
      { id: "t1", label: "影视评论", type: "TOPIC" },
      { id: "p1", label: "银河影评", type: "PODCAST" },
      { id: "p2", label: "影迷的角落", type: "PODCAST" },
      { id: "e1", label: "电影节单集", type: "EPISODE", jump_url: "/episode/e1" },
      { id: "e2", label: "另一场讨论", type: "EPISODE", jump_url: "/episode/e2" },
      { id: "s1", label: "这场放映的观众反应很热烈。", type: "SEGMENT", start_ms: 65000, jump_url: "/episode/e1?t=65" },
      { id: "s1-next", label: "第二场放映有另一种反应。", type: "SEGMENT", start_ms: 89000, jump_url: "/episode/e1?t=89" },
      { id: "s2", label: "评论者从叙事角度展开讨论。", type: "SEGMENT", start_ms: 72000, jump_url: "/episode/e2?t=72" },
    ],
    edges: [
      { source: "s1", target: "e1", type: "FROM_EPISODE" },
      { source: "s1-next", target: "e1", type: "FROM_EPISODE" },
      { source: "s2", target: "e2", type: "FROM_EPISODE" },
      { source: "e1", target: "p1", type: "RELATED_TO" },
      { source: "e2", target: "p2", type: "RELATED_TO" },
    ],
  });
  await open();
  const sources = wrapper.get('[aria-label="主题原文"]');
  expect(sources.text()).toContain("电影节单集");
  expect(sources.get('a[href="/episode/e1?t=65"]').text()).toContain("1:05");
  expect(sources.get('a[href="/episode/e1?t=89"]').text()).toContain("1:29");
  expect(sources.text()).toContain("另一场讨论");
  expect(sources.get('a[href="/episode/e2?t=72"]').text()).toContain("1:12");
  expect(wrapper.get('[aria-label="知识星图"]').findAll(".topic-star")).toHaveLength(3);
});

it("leaves discovery open when a previously visited topic catalog finishes loading", async () => {
  let resolveConstellation: (value: GraphData) => void = () => {};
  vi.mocked(fetchTopicConstellation).mockImplementationOnce(() => new Promise((resolve) => { resolveConstellation = resolve; }));
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: "/explore", component: ExploreView },
    { path: "/discover", component: { template: "<h1>发现播客</h1>" } },
  ] });
  await router.push("/explore");
  wrapper = mount(RouterView, { global: { plugins: [router] } });
  expect(fetchTopicConstellation).toHaveBeenCalledOnce();
  await router.push("/discover");
  await flushPromises();
  resolveConstellation(constellation);
  await flushPromises();
  expect(router.currentRoute.value.fullPath).toBe("/discover");
  expect(wrapper.get("h1").text()).toBe("发现播客");
});
