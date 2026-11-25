import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia } from "pinia";
import { nextTick } from "vue";
import PlayerBar from "../src/components/PlayerBar.vue";
import { usePlayerStore } from "../src/stores/player";
import { mockMedia } from "./media";

const track = {
  episodeId: "episode-a",
  episodeTitle: "第一集",
  audioUrl: "https://example.test/a.mp3",
  startMs: 30000,
};

describe("global audio playback", () => {
  let wrapper: VueWrapper;
  let media: HTMLAudioElement;
  let controls: ReturnType<typeof mockMedia>;
  let player: ReturnType<typeof usePlayerStore>;

  beforeEach(() => {
    localStorage.clear();
    controls = mockMedia();
    const pinia = createPinia();
    wrapper = mount(PlayerBar, { global: { plugins: [pinia],
      stubs: { RouterLink: { props: ["to"], template: '<a :href="to"><slot /></a>' } } } });
    player = usePlayerStore(pinia);
    media = wrapper.get("audio").element;
  });

  afterEach(() => {
    wrapper.unmount();
    vi.restoreAllMocks();
  });

  it("loads the first requested track before seeking and playing", async () => {
    expect(wrapper.find("footer").exists()).toBe(false);
    player.playSegment(track);
    await nextTick();
    expect(media.src).toBe(track.audioUrl);
    expect(controls.play).not.toHaveBeenCalled();
    controls.ready(media);
    await flushPromises();
    expect(media.currentTime).toBe(30);
    expect(player.playing).toBe(true);
    expect(wrapper.findAll("audio")).toHaveLength(1);

    media.currentTime = 65.25;
    await wrapper.get("audio").trigger("timeupdate");
    expect(player.currentTimeMs).toBe(65250);
    expect(wrapper.text()).toContain("1:05 / 5:00");
  });

  it("seeks an already loaded episode without downloading it again", async () => {
    player.playSegment(track);
    await nextTick();
    controls.ready(media);
    await flushPromises();
    const loads = controls.load.mock.calls.length;

    player.playSegment({ ...track, startMs: 90000, segmentId: "second" });
    await nextTick();
    expect(media.currentTime).toBe(90);
    expect(controls.load).toHaveBeenCalledTimes(loads);

    media.currentTime = 95;
    player.playSegment({ ...track, startMs: 90000, segmentId: "second" });
    await nextTick();
    expect(media.currentTime).toBe(90);
    expect(wrapper.get("audio").element).toBe(media);
  });

  it("records actual audio listened to, excluding seeks", async () => {
    player.playSegment(track);
    await nextTick();
    controls.ready(media);
    await flushPromises();
    player.seekTo(90000);
    await nextTick();
    await wrapper.get("audio").trigger("timeupdate");
    expect(localStorage.getItem("podcastark.activity.v1")).toBeNull();

    vi.spyOn(media, "played", "get").mockReturnValue({ length: 1, start: () => 90, end: () => 101 });
    media.currentTime = 101;
    await wrapper.get("audio").trigger("timeupdate");
    expect(localStorage.getItem("podcastark.activity.v1")).toBe(
      '[{"kind":"listen","episode_id":"episode-a","position_ms":101000}]',
    );
  });

  it("keeps a paused track paused when its progress is adjusted", async () => {
    player.playSegment(track);
    await nextTick();
    controls.ready(media);
    await flushPromises();
    await wrapper.get('[aria-label="暂停播放"]').trigger("click");
    const plays = controls.play.mock.calls.length;
    await wrapper.get('input[aria-label="播放进度"]').setValue("120000");
    expect(media.currentTime).toBe(120);
    expect(player.playing).toBe(false);
    expect(controls.play).toHaveBeenCalledTimes(plays);
  });

  it("releases the previous source when switching tracks and when closing", async () => {
    player.playSegment(track);
    await nextTick();
    controls.ready(media);
    await flushPromises();
    player.playSegment({ ...track, episodeId: "episode-b", audioUrl: "https://example.test/b.mp3", startMs: 5000 });
    await nextTick();
    expect(media.paused).toBe(true);
    expect(player.loading).toBe(true);
    controls.ready(media);
    await flushPromises();
    expect(media.currentTime).toBe(5);
    await wrapper.get('[aria-label="关闭播放器"]').trigger("click");
    expect(media.hasAttribute("src")).toBe(false);
    expect(media.paused).toBe(true);
    expect(wrapper.find("footer").exists()).toBe(false);
    expect(player.currentTimeMs).toBe(0);
  });

  it("explains blocked autoplay and allows a user initiated retry", async () => {
    controls.play.mockRejectedValueOnce(new DOMException("Blocked", "NotAllowedError"));
    player.playSegment(track);
    await nextTick();
    controls.ready(media);
    await flushPromises();
    expect(wrapper.get('[role="alert"]').text()).toContain("请点击播放");
    expect(player.playing).toBe(false);
    await wrapper.get('[aria-label="播放本集"]').trigger("click");
    await flushPromises();
    expect(player.playing).toBe(true);
    expect(wrapper.find('[role="alert"]').exists()).toBe(false);
  });

  it("ignores a late playback failure from a track that has been replaced", async () => {
    let rejectOld: (error: Error) => void = () => {};
    controls.play.mockImplementationOnce(() => new Promise((_resolve, reject) => { rejectOld = reject; }));
    player.playSegment(track);
    await nextTick();
    controls.ready(media);
    player.playSegment({ ...track, episodeId: "episode-b", audioUrl: "https://example.test/b.mp3" });
    await nextTick();
    rejectOld(new Error("Cancelled source"));
    await flushPromises();
    expect(player.error).toBe("");
    controls.ready(media);
    await flushPromises();
    expect(player.playing).toBe(true);
  });

  it("applies volume, mute and playback speed to the native audio element", async () => {
    player.playSegment(track);
    await nextTick();
    controls.ready(media);
    await flushPromises();
    await wrapper.get('[aria-label="音量"]').setValue("0.4");
    expect(media.volume).toBe(.4);
    await wrapper.get('[aria-label="静音"]').trigger("click");
    expect(media.muted).toBe(true);
    await wrapper.get('[aria-label="切换播放速度"]').trigger("click");
    expect(media.playbackRate).toBe(1.25);
    expect(wrapper.get('[aria-label="切换播放速度"]').text()).toBe("1.25×");
    player.playSegment({ ...track, episodeId: "other", audioUrl: "https://example.test/other.mp3" });
    await nextTick();
    controls.ready(media);
    await flushPromises();
    expect(media.volume).toBe(.4);
    expect(media.playbackRate).toBe(1.25);
    await wrapper.get('[aria-label="取消静音"]').trigger("click");
    expect(media.muted).toBe(false);
  });

  it("bounds skip controls to the track without resuming paused playback", async () => {
    player.playSegment(track);
    await nextTick();
    controls.ready(media);
    await flushPromises();
    await wrapper.get('[aria-label="暂停播放"]').trigger("click");
    const plays = controls.play.mock.calls.length;
    await wrapper.get('[aria-label="后退 15 秒"]').trigger("click");
    await wrapper.get('[aria-label="后退 15 秒"]').trigger("click");
    expect(media.currentTime).toBe(0);
    await wrapper.get('[aria-label="播放进度"]').setValue("299000");
    await wrapper.get('[aria-label="前进 15 秒"]').trigger("click");
    expect(media.currentTime).toBe(300);
    expect(controls.play).toHaveBeenCalledTimes(plays);
    expect(player.playing).toBe(false);
  });
});
