export const iconPaths = {
  brand: "M3 16V9m5 10V4m6 13V7m5 7v-4M2 20c6 2 14 2 20-2",
  search: "M21 21l-5-5M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0",
  home: "m3 10 9-7 9 7v10H3Zm6 10v-7h6v7",
  compass: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0m-5-4-2.5 5.5L8 16l2.5-5.5Z",
  book: "M3 4h7l2 2 2-2h7v15h-7l-2 2-2-2H3Zm9 2v15",
  library: "M4 4v16M9 4v16m5-15 6 14M2 21h20",
  settings: "M4 7h16M4 17h16M8 4v6m8 4v6",
  play: "m8 5 11 7-11 7Z",
  pause: "M7 5h3v14H7Zm7 0h3v14h-3Z",
  back: "M4 10a8 8 0 1 1 0 6m0-13v7h7",
  forward: "M20 10a8 8 0 1 0 0 6m0-13v7h-7",
  volume: "M3 9h4l5-4v14l-5-4H3Zm13-1a6 6 0 0 1 0 8m3-11a10 10 0 0 1 0 14",
  muted: "M3 9h4l5-4v14l-5-4H3Zm14 0 5 6m0-6-5 6",
  clock: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M12 7v5l3 2",
  close: "m6 6 12 12M6 18 18 6",
  menu: "M4 6h16M4 12h16M4 18h16",
  check: "m5 12 4 4L19 6",
  link: "m9 15 6-6m-5-3 2-2a5 5 0 0 1 7 7l-2 2m-3 5-2 2a5 5 0 0 1-7-7l2-2",
  filter: "M4 5h16M7 12h10m-7 7h4",
  chevron: "m9 5 7 7-7 7",
} satisfies Record<string, string>;

export type IconName = keyof typeof iconPaths;
