import { beforeEach, afterEach, expect, it, vi } from "vitest";
import { mount, flushPromises, type VueWrapper } from "@vue/test-utils";
import AdminView from "../src/views/AdminView.vue";
import { fetchAdminJobs, fetchAdminStats, fetchExperimentSearch } from "../src/api/client";
vi.mock("../src/api/client", () => ({ fetchAdminJobs: vi.fn(), fetchAdminStats: vi.fn(), fetchExperimentSearch: vi.fn() }));
let wrapper: VueWrapper;
beforeEach(() => {
  vi.mocked(fetchAdminStats).mockResolvedValue({ podcasts: 1, episodes: 2, segments: 3, indexed_segments: 3,
    audio_hours: 1, processing_jobs: {}, metadata_index_delay_sec: 1, full_index_delay_sec: 2,
    search_latency_p95_ms: null, search_sample_count: 0, search_latency_scope: "process_last_1000_successful_searches", search_backend_available: true });
  vi.mocked(fetchAdminJobs).mockImplementation(async ({ page = 1 }) => ({ page, total: 51, page_size: 50, has_next: page === 1, items: [] }));
  vi.mocked(fetchExperimentSearch).mockResolvedValue({});
});
afterEach(() => { wrapper?.unmount(); vi.clearAllMocks(); });
it("paginates jobs, resets the page when filtering, and labels missing measurements", async () => {
  wrapper = mount(AdminView, { global: { stubs: { MetricChart: true } } });
  await flushPromises();
  expect(wrapper.text()).toContain("暂无样本");
  expect(wrapper.text()).toContain("暂无已完成实验");
  await wrapper.findAll("button").find((button) => button.text() === "下一页任务")!.trigger("click");
  await flushPromises();
  expect(fetchAdminJobs).toHaveBeenLastCalledWith({ page: 2, status: undefined });
  await wrapper.get('select[aria-label="任务状态"]').setValue("FAILED");
  await flushPromises();
  expect(fetchAdminJobs).toHaveBeenLastCalledWith({ page: 1, status: "FAILED" });
});
it("displays stored experiment metrics without replacing missing values with zero", async () => {
  vi.mocked(fetchExperimentSearch).mockResolvedValue({ experiment_id: "real-eval", query: "Python", modes: [
    { mode: "keyword", recall_at_10: 0.5, mrr: 1, ndcg: null, latency_ms: 25 },
  ] });
  wrapper = mount(AdminView, { global: { stubs: { MetricChart: true } } });
  await flushPromises();
  expect(wrapper.text()).toContain("real-eval");
  expect(wrapper.get("section table").text()).toContain("未计算");
});
