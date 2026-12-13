// What lights up when a device is hovered: its direct connections plus the
// whole way up its tree to the top (usually the internet uplink), so the path
// the traffic takes is visible end to end.

const key = (a, b) => `${a}|${b}`;

/**
 * @param {string} id      hovered node id
 * @param {{a: string, b: string}[]} edges  every drawn line
 * @param {(id: string) => string | null | undefined} parentOf
 * @returns {{nodes: Set<string>, edges: Set<string>}}  edge keys are "a|b" as drawn
 */
export function litPath(id, edges, parentOf) {
  const nodes = new Set([id]);
  const lit = new Set();
  for (const e of edges) {
    if (e.a === id || e.b === id) {
      nodes.add(e.a);
      nodes.add(e.b);
      lit.add(key(e.a, e.b));
    }
  }
  // up the parent chain; `seen` stops a cycle (rejected on save, but possible
  // in a half-edited config)
  const drawn = new Set(edges.map((e) => key(e.a, e.b)));
  const seen = new Set([id]);
  for (let child = id, parent = parentOf(id); parent && !seen.has(parent);
       child = parent, parent = parentOf(parent)) {
    seen.add(parent);
    nodes.add(parent);
    if (drawn.has(key(parent, child))) lit.add(key(parent, child));
  }
  return { nodes, edges: lit };
}
