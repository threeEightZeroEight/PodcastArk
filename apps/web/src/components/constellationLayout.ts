import type { GraphData, GraphNode } from "../api/types";

interface Bounds { x: number; y: number; width: number; height: number }
interface Point { x: number; y: number }

export function layoutConstellation(data: GraphData, width: number, height: number): Map<string, Point> {
  const neighbors = new Map<string, string[]>(data.nodes.map(node => [node.id, []]));
  for (const { source, target } of data.edges) {
    neighbors.get(source)?.push(target);
    neighbors.get(target)?.push(source);
  }
  const nodes = new Map(data.nodes.map(node => [node.id, node]));
  const groups: GraphNode[][] = [];
  for (const node of data.nodes) {
    if (!nodes.has(node.id)) continue;
    const group = [node];
    nodes.delete(node.id);
    for (const member of group) {
      for (const id of neighbors.get(member.id) ?? []) {
        const neighbor = nodes.get(id);
        if (neighbor) group.push(neighbor);
        nodes.delete(id);
      }
    }
    groups.push(group);
  }
  groups.sort((a, b) => b.length - a.length);

  const positions = new Map<string, Point>();
  let seed = 73;
  function random() {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return seed / 4294967296;
  }

  function place(group: GraphNode[], bounds: Bounds) {
    const marginX = Math.min(bounds.width * 0.15, 32);
    const marginY = Math.min(bounds.height * 0.15, 26);
    const spanX = bounds.width - 2 * marginX;
    const spanY = bounds.height - 2 * marginY;
    const distance = Math.sqrt(spanX * spanY / group.length) * 0.84;
    const points = group.map(({ id }) => ({ id, x: spanX * random(), y: spanY * random(), dx: 0, dy: 0 }));
    const index = new Map(points.map(point => [point.id, point]));
    const links = data.edges.flatMap(edge => {
      const a = index.get(edge.source);
      const b = index.get(edge.target);
      return a && b ? [{ a, b }] : [];
    });

    for (let step = 0; step < 145; step++) {
      for (const point of points) {
        point.dx = (spanX / 2 - point.x) * 0.11;
        point.dy = (spanY / 2 - point.y) * 0.11;
      }
      for (const [i, a] of points.entries()) {
        for (let j = i + 1; j < points.length; j++) {
          const b = points[j];
          const dx = a.x - b.x;
          const dy = a.y - b.y;
          const length = Math.max(Math.hypot(dx, dy), 1);
          const force = distance ** 3 / length ** 3 * 0.34;
          a.dx += dx * force; a.dy += dy * force;
          b.dx -= dx * force; b.dy -= dy * force;
        }
      }
      for (const { a, b } of links) {
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        const length = Math.max(Math.hypot(dx, dy), 1);
        const force = (length - distance * 0.78) / length * 0.72;
        a.dx += dx * force; a.dy += dy * force;
        b.dx -= dx * force; b.dy -= dy * force;
      }
      const pace = 0.17 * (1 - step / 155);
      for (const point of points) {
        const scale = Math.min(pace, (distance * 0.22) / Math.max(1, Math.hypot(point.dx, point.dy)));
        point.x = Math.min(spanX, Math.max(0, point.x + point.dx * scale));
        point.y = Math.min(spanY, Math.max(0, point.y + point.dy * scale));
      }
    }

    for (const point of points) {
      positions.set(point.id, {
        x: (bounds.x + marginX + point.x) / width * 100,
        y: (bounds.y + marginY + point.y) / height * 100,
      });
    }
  }

  function distribute(parts: GraphNode[][], bounds: Bounds) {
    if (parts.length <= 1) {
      if (parts[0]) place(parts[0], bounds);
      return;
    }
    const weights = parts.map(part => Math.max(2, part.length));
    const total = weights.reduce((sum, weight) => sum + weight, 0);
    let split = 1;
    let weight = weights[0];
    while (split < parts.length - 1 && weight + weights[split] / 2 < total / 2) {
      weight += weights[split++];
    }
    if (bounds.width >= bounds.height) {
      const cut = bounds.width * weight / total;
      distribute(parts.slice(0, split), { ...bounds, width: cut });
      distribute(parts.slice(split), { ...bounds, x: bounds.x + cut, width: bounds.width - cut });
    } else {
      const cut = bounds.height * weight / total;
      distribute(parts.slice(0, split), { ...bounds, height: cut });
      distribute(parts.slice(split), { ...bounds, y: bounds.y + cut, height: bounds.height - cut });
    }
  }

  distribute(groups, { x: width * 0.025, y: 0, width: width * 0.95, height });
  return positions;
}
