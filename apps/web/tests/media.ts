import { vi } from "vitest";

export function mockMedia() {
  const states = new WeakMap<HTMLMediaElement, { paused: boolean; ready: number; duration: number }>();
  function state(media: HTMLMediaElement) {
    let value = states.get(media);
    if (!value) {
      value = { paused: true, ready: 0, duration: NaN };
      states.set(media, value);
    }
    return value;
  }
  vi.spyOn(HTMLMediaElement.prototype, "paused", "get").mockImplementation(function () {
    return state(this).paused;
  });
  vi.spyOn(HTMLMediaElement.prototype, "readyState", "get").mockImplementation(function () {
    return state(this).ready;
  });
  vi.spyOn(HTMLMediaElement.prototype, "duration", "get").mockImplementation(function () {
    return state(this).duration;
  });
  const load = vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(function () {
    Object.assign(state(this), { paused: true, ready: 0, duration: NaN });
    this.currentTime = 0;
  });
  const pause = vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(function () {
    const wasPaused = state(this).paused;
    state(this).paused = true;
    if (!wasPaused) this.dispatchEvent(new Event("pause"));
  });
  const play = vi.spyOn(HTMLMediaElement.prototype, "play").mockImplementation(function () {
    state(this).paused = false;
    this.dispatchEvent(new Event("play"));
    return Promise.resolve();
  });
  function ready(media: HTMLMediaElement, duration = 300) {
    Object.assign(state(media), { ready: 1, duration });
    media.dispatchEvent(new Event("loadedmetadata"));
    media.dispatchEvent(new Event("canplay"));
  }
  return { load, pause, play, ready };
}
