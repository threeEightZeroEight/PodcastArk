import { beforeEach, afterEach, expect, it, vi } from "vitest";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createRouter, createMemoryHistory, RouterView } from "vue-router";
import ExploreView from "../src/views/ExploreView.vue";
import { fetchTopics, fetchTopicGraph, fetchTopicTrend, fetchTopicOpinions } from "../src/api/client";
import type { CatalogResponse, OpinionResponse } from "../src/api/types";

vi.mock("../src/api/client", () => ({ fetchTopics: vi.fn(), fetchTopicGraph: vi.fn(), fetchTopicTrend: vi.fn(), fetchTopicOpinions: vi.fn() }));
let wrapper: VueWrapper;
const evidence: OpinionResponse = {
  topic_id: "t1", topic_name: "Python", proposition: "Python is maintainable", insufficient_evidence: true,
  insufficient_evidence_detail: "仅有一个播客来源", stances: [], candidate_evidence: [{
    claim_id: "c", claim_text: "A claim", evidence_text: "This is the literal source quotation.", segment_id: "s",
    episode_id: "ep", podcast_id: "pod", episode_title: "原始节目", start_ms: 65000, end_ms: 70000,
    jump_url: "/episode/ep?t=65", confidence: 0.5,
  }],
};
beforeEach(() => {
  vi.mocked(fetchTopics).mockResolvedValue({ total: 2, limit: 100, offset: 0,
    items: [{ id: "t1", name: "Python" }, { id: "t2", name: "Data" }] });
  vi.mocked(fetchTopicGraph).mockResolvedValue({ nodes: [], edges: [] });
  vi.mocked(fetchTopicTrend).mockResolvedValue({ topic_id: "t1", range: "month", points: [] });
  vi.mocked(fetchTopicOpinions).mockResolvedValue(evidence);
});
afterEach(() => { wrapper?.unmount(); vi.clearAllMocks(); });
async function open(path = "/explore?topic=t1") {
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: "/explore", component: ExploreView }, { path: "/episode/:id", component: { template: "<div />" } },
  ] });
  await router.push(path); await router.isReady();
  wrapper = mount(ExploreView, { global: { plugins: [router], stubs: { KnowledgeGraph: true, TrendChart: true } } });
  await flushPromises();
  return router;
}

it("browses published topics and requests comparison only for a submitted proposition", async () => {
  await open();
  expect(wrapper.get('select[aria-label="选择主题"]').text()).toContain("Python");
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

it("loads a default topic in place and keeps an explicit selection in the URL", async () => {
  const router = await open("/explore");
  const select = wrapper.get('select[aria-label="选择主题"]');
  expect(router.currentRoute.value.fullPath).toBe("/explore");
  expect(fetchTopicGraph).toHaveBeenCalledWith("t1", 2);
  await select.setValue("t2");
  await flushPromises();
  expect(router.currentRoute.value.fullPath).toBe("/explore?topic=t2");
  expect(fetchTopicGraph).toHaveBeenLastCalledWith("t2", 2);
});

it("leaves discovery open when a previously visited topic catalog finishes loading", async () => {
  let resolveCatalog: (value: CatalogResponse) => void = () => {};
  vi.mocked(fetchTopics).mockImplementationOnce(() => new Promise((resolve) => { resolveCatalog = resolve; }));
  const router = createRouter({ history: createMemoryHistory(), routes: [
    { path: "/explore", component: ExploreView },
    { path: "/discover", component: { template: "<h1>发现播客</h1>" } },
  ] });
  await router.push("/explore");
  wrapper = mount(RouterView, { global: { plugins: [router], stubs: { KnowledgeGraph: true, TrendChart: true } } });
  expect(fetchTopics).toHaveBeenCalledOnce();
  await router.push("/discover");
  await flushPromises();
  resolveCatalog({ total: 1, limit: 100, offset: 0, items: [{ id: "t1", name: "Python" }] });
  await flushPromises();
  expect(router.currentRoute.value.fullPath).toBe("/discover");
  expect(wrapper.get("h1").text()).toBe("发现播客");
});
