import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia } from "pinia";
import EpisodesView from "../src/views/EpisodesView.vue";
import { fetchEpisodes } from "../src/api/client";
import type { EpisodeListResponse } from "../src/api/types";

vi.mock("../src/api/client", () => ({ fetchEpisodes: vi.fn(), fetchEpisode: vi.fn() }));
let wrapper: VueWrapper;
function result(title = "第一集"): EpisodeListResponse {
  return { total: 121, count: 1, limit: 60, offset: 0,
    items: [{ id: "ep", podcast_id: "pod", title, status: "INDEXED", has_summary: 1 }] };
}
async function open() {
  wrapper = mount(EpisodesView, { global: { plugins: [createPinia()],
    stubs: { RouterLink: { props: ["to"], template: '<a :href="to"><slot /></a>' } } } });
  await flushPromises();
}
beforeEach(() => { vi.mocked(fetchEpisodes).mockResolvedValue(result()); });
afterEach(() => { wrapper?.unmount(); vi.resetAllMocks(); });

it("keeps the selected status when browsing the episode catalog", async () => {
  await open();
  await wrapper.get('[aria-label="节目状态"]').setValue("FAILED");
  await flushPromises();
  expect(fetchEpisodes).toHaveBeenLastCalledWith({ status: "FAILED", limit: 60, offset: 0 });
  await wrapper.findAll("button").find(button => button.text() === "下一页")!.trigger("click");
  await flushPromises();
  expect(fetchEpisodes).toHaveBeenLastCalledWith({ status: "FAILED", limit: 60, offset: 60 });
  expect(wrapper.get('[aria-label="单集分页"]').text()).toContain("第 2 / 3 页");
});

it("does not replace a new status selection with an older catalog response", async () => {
  let resolveOld: (data: EpisodeListResponse) => void = () => {};
  vi.mocked(fetchEpisodes).mockImplementationOnce(() => new Promise(done => { resolveOld = done; }));
  vi.mocked(fetchEpisodes).mockResolvedValueOnce(result("当前筛选节目"));
  await open();
  await wrapper.get('[aria-label="节目状态"]').setValue("FAILED");
  await flushPromises();
  resolveOld(result("已过期的节目"));
  await flushPromises();
  expect(wrapper.text()).toContain("当前筛选节目");
  expect(wrapper.text()).not.toContain("已过期的节目");
});
