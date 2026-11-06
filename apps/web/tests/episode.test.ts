import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia } from "pinia";
import { defineComponent } from "vue";
import { createMemoryHistory, createRouter, RouterView, type Router } from "vue-router";
import EpisodeView from "../src/views/EpisodeView.vue";
import PlayerBar from "../src/components/PlayerBar.vue";
import { fetchEpisode, fetchTranscript } from "../src/api/client";
import type { Episode } from "../src/api/types";
import { mockMedia } from "./media";

vi.mock("../src/api/client", () => ({ fetchEpisode: vi.fn(), fetchTranscript: vi.fn() }));

function episode(id: string): Episode {
  return { episode_id: id, podcast_id: "podcast", title: `单集 ${id}`, status: "INDEXED", audio_url: `https://example.test/${id}.mp3` };
}

describe("timestamp links and transcript playback", () => {
  let wrapper: VueWrapper | undefined;
  let router: Router;
  let controls: ReturnType<typeof mockMedia>;

  beforeEach(() => {
    controls = mockMedia();
    vi.mocked(fetchEpisode).mockImplementation(async (id) => episode(id));
    vi.mocked(fetchTranscript).mockImplementation(async (id) => ({
      episode_id: id,
      segments: [
        { segment_id: `${id}-1`, start_ms: 0, end_ms: 60000, text: "第一段原文" },
        { segment_id: `${id}-2`, start_ms: 60000, end_ms: 120000, text: "第二段原文" },
      ],
    }));
  });

  afterEach(() => {
    wrapper?.unmount();
    vi.restoreAllMocks();
    vi.mocked(fetchEpisode).mockReset();
    vi.mocked(fetchTranscript).mockReset();
  });

  async function open(path: string) {
    router = createRouter({ history: createMemoryHistory(), routes: [{ path: "/episode/:id", component: EpisodeView }] });
    await router.push(path);
    await router.isReady();
    wrapper = mount(defineComponent({ components: { RouterView, PlayerBar }, template: "<RouterView /><PlayerBar />" }), {
      global: { plugins: [createPinia(), router] },
    });
    await flushPromises();
    return wrapper.get("audio").element as HTMLAudioElement;
  }

  it("opens a timestamp link and seeks when only its timestamp changes", async () => {
    const audio = await open("/episode/a?t=45.5");
    controls.ready(audio);
    await flushPromises();
    expect(audio.currentTime).toBe(45.5);
    expect(wrapper!.findAll("audio")).toHaveLength(1);
    await router.push("/episode/a?t=80");
    await flushPromises();
    expect(audio.currentTime).toBe(80);
    expect(fetchEpisode).toHaveBeenCalledTimes(1);
    expect(wrapper!.get('[aria-current="true"]').text()).toContain("第二段原文");
  });

  it("loads the new episode when the router reuses the episode view", async () => {
    const audio = await open("/episode/a?t=45");
    controls.ready(audio);
    await flushPromises();
    await router.push("/episode/b?t=15");
    await flushPromises();
    expect(wrapper!.get("h2").text()).toBe("单集 b");
    expect(fetchTranscript).toHaveBeenLastCalledWith("b");
    expect(audio.src).toBe("https://example.test/b.mp3");
    controls.ready(audio);
    await flushPromises();
    expect(audio.currentTime).toBe(15);
  });

  it("does not replace the current episode with a stale request", async () => {
    let resolveOld: (value: Episode) => void = () => {};
    vi.mocked(fetchEpisode).mockImplementationOnce(() => new Promise((resolve) => { resolveOld = resolve; }));
    const audio = await open("/episode/a?t=45");
    await router.push("/episode/b?t=15");
    await flushPromises();
    resolveOld(episode("a"));
    await flushPromises();
    expect(wrapper!.get("h2").text()).toBe("单集 b");
    expect(audio.src).toBe("https://example.test/b.mp3");
  });

  it("starts from a clicked transcript and highlights the actual playback position", async () => {
    const audio = await open("/episode/a");
    expect(wrapper!.find("footer").exists()).toBe(false);
    await wrapper!.findAll("button.seg")[1].trigger("click");
    controls.ready(audio);
    await flushPromises();
    expect(audio.currentTime).toBe(60);
    audio.currentTime = 20;
    await wrapper!.get("audio").trigger("timeupdate");
    expect(wrapper!.get('[aria-current="true"]').text()).toContain("第一段原文");
  });

  it.each(["-5", "bad", "Infinity", ""])("ignores an invalid timestamp %s", async (timestamp) => {
    await open(`/episode/a?t=${timestamp}`);
    expect(wrapper!.find("footer").exists()).toBe(false);
    expect(controls.play).not.toHaveBeenCalled();
  });

  it("keeps audio available when the transcript request fails", async () => {
    vi.mocked(fetchTranscript).mockRejectedValueOnce(new Error("暂时不可用"));
    const audio = await open("/episode/a?t=10");
    controls.ready(audio);
    await flushPromises();
    expect(wrapper!.get('[role="alert"]').text()).toContain("转写加载失败");
    expect(audio.currentTime).toBe(10);
    expect(audio.paused).toBe(false);
  });
});
