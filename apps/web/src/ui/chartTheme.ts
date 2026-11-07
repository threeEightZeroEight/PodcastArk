export const dataColors = {
  olive: "#707b46",
  teal: "#3f716c",
  ochre: "#9e7033",
  clay: "#a45946",
  slate: "#67788a",
};

// Canvas renderers need resolved colors instead of CSS custom property references.
export function readChartTheme(element: HTMLElement) {
  const style = getComputedStyle(element);
  const value = (token: string) => style.getPropertyValue(token).trim();
  return {
    ink: value("--fg"),
    muted: value("--muted"),
    paper: value("--surface"),
    border: value("--line-strong"),
    grid: value("--line"),
    fontFamily: value("--font-ui"),
  };
}
