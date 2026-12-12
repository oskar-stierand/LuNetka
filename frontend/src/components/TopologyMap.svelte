<script>
  import { onMount, tick } from 'svelte';
  import { NODE_ICONS, LINK_ICONS } from '../lib/icons.js';
  import { statusText } from '../lib/status.js';

  /**
   * view:   {sites: [{id, name, position, levels: [[nodeId]]}], edges: [{a, b, kind, label}]}
   * nodes:  {id: node} from the public config
   * status: {id: status} from /api/status
   */
  let { view, nodes, status, onselect } = $props();

  let mapEl;
  const cardEls = {};
  let size = $state({ w: 0, h: 0 });
  let lines = $state([]);
  let hovered = $state(null);

  // Below this width the trees stack and each row of children wraps (see the
  // matching @media block in <style>); keep the two numbers in step.
  const COMPACT = '(max-width: 760px)';

  const topSites = $derived(view.sites.filter((s) => s.position !== 'bottom'));
  const bottomSites = $derived(view.sites.filter((s) => s.position === 'bottom'));

  const neighbours = $derived.by(() => {
    if (!hovered) return null;
    const set = new Set([hovered]);
    for (const e of view.edges) {
      if (e.a === hovered) set.add(e.b);
      if (e.b === hovered) set.add(e.a);
    }
    return set;
  });

  function measure() {
    if (!mapEl) return;
    const mr = mapEl.getBoundingClientRect();
    const compact = window.matchMedia(COMPACT).matches;
    // offset*, not scroll*: the svg itself would keep scrollHeight from shrinking
    size = { w: mapEl.offsetWidth, h: mapEl.offsetHeight };
    const box = (el) => {
      const r = el.getBoundingClientRect();
      const x = r.left - mr.left;
      const y = r.top - mr.top;
      return { cx: x + r.width / 2, cy: y + r.height / 2, top: y, bottom: y + r.height };
    };
    lines = view.edges
      .filter((e) => cardEls[e.a] && cardEls[e.b])
      .map((e) => {
        const p = box(cardEls[e.a]);
        const q = box(cardEls[e.b]);
        let lx = (p.cx + q.cx) / 2;
        let ly = (p.cy + q.cy) / 2;
        // When a row of children wraps, the midpoint of a line to the second
        // row lands behind a card of the first row. Put the label in the gap
        // just above the child instead, on the line itself.
        const sameTree = cardEls[e.a].closest('.tree') === cardEls[e.b].closest('.tree');
        if (compact && sameTree) {
          const [hi, lo] = p.cy <= q.cy ? [p, q] : [q, p];
          const y = lo.top - 18;
          if (y > hi.bottom && lo.cy !== hi.cy) {
            ly = y;
            lx = hi.cx + ((lo.cx - hi.cx) * (y - hi.cy)) / (lo.cy - hi.cy);
          }
        }
        return { ...e, x1: p.cx, y1: p.cy, x2: q.cx, y2: q.cy, lx, ly };
      });
    if (compact) tick().then(spreadLabels);
  }

  // Sibling labels in the same narrow gap can touch; push overlapping pairs
  // apart sideways (compact layout only; desktop labels keep the midpoint).
  function spreadLabels() {
    if (!mapEl) return;
    const els = mapEl.querySelectorAll('.elabel');
    const labelled = lines.filter((e) => e.label);
    if (els.length !== labelled.length) return;
    const items = labelled.map((e, i) => ({ e, w: els[i].offsetWidth, h: els[i].offsetHeight }));
    for (let i = 0; i < items.length; i++) {
      for (let j = i + 1; j < items.length; j++) {
        const [a, b] = items[i].e.lx <= items[j].e.lx ? [items[i], items[j]] : [items[j], items[i]];
        if (Math.abs(a.e.ly - b.e.ly) >= (a.h + b.h) / 2) continue;
        const overlap = (a.w + b.w) / 2 + 4 - (b.e.lx - a.e.lx);
        if (overlap > 0) {
          a.e.lx -= overlap / 2;
          b.e.lx += overlap / 2;
        }
      }
    }
  }

  // Lines follow the cards: watch the map and every card, because a card can
  // change height (status text arriving) without the map changing size.
  let ro;

  $effect(() => {
    view; // re-measure whenever the topology changes
    tick().then(() => {
      if (ro) {
        ro.disconnect();
        ro.observe(mapEl);
        for (const el of Object.values(cardEls)) if (el) ro.observe(el);
      }
      measure();
    });
  });

  onMount(() => {
    ro = new ResizeObserver(() => measure());
    ro.observe(mapEl);
    for (const el of Object.values(cardEls)) if (el) ro.observe(el);
    return () => ro.disconnect();
  });

  const edgeClass = (e) =>
    !neighbours ? '' : e.a === hovered || e.b === hovered ? 'hl' : 'dim';
</script>

{#snippet tree(site)}
  <section class="tree" class:bottom={site.position === 'bottom'} aria-label={site.name}>
    <h2 class="tlabel">{site.name}</h2>
    {#each site.levels as level, i (i)}
      <div class="level">
        {#each level as id (id)}
          {@const n = nodes[id]}
          {@const s = status[id]}
          <button
            type="button"
            class="node"
            class:hub={n.hub}
            class:ts-node={n.type === 'tailscale'}
            class:dim={neighbours && !neighbours.has(id)}
            class:hl={hovered === id}
            bind:this={cardEls[id]}
            onmouseenter={() => (hovered = id)}
            onmouseleave={() => (hovered = null)}
            onfocus={() => (hovered = id)}
            onblur={() => (hovered = null)}
            onclick={() => onselect?.(id)}
          >
            <span class="ic">{@html NODE_ICONS[n.type] || NODE_ICONS.other}</span>
            <span class="nm">{n.name}</span>
            {#if n.meta}<span class="meta">{n.meta}</span>{/if}
            <span class="live">{statusText(s)}</span>
            <span class="sdot {s?.state || 'pending'}"></span>
          </button>
        {/each}
      </div>
    {/each}
  </section>
{/snippet}

<div class="wrap">
  <div class="map" bind:this={mapEl}>
    <svg class="edges" width={size.w} height={size.h} viewBox="0 0 {size.w} {size.h}" aria-hidden="true">
      {#each lines as e (e.a + '|' + e.b)}
        <path class="edge {e.kind} {edgeClass(e)}" d="M{e.x1} {e.y1} L{e.x2} {e.y2}" />
      {/each}
    </svg>
    <div class="labels" aria-hidden="true">
      {#each lines.filter((e) => e.label) as e (e.a + '|' + e.b)}
        <span class="elabel {edgeClass(e)}" style="left:{e.lx}px; top:{e.ly}px">
          <span class="licon k-{e.kind}">{@html LINK_ICONS[e.kind] || ''}</span>{e.label}
        </span>
      {/each}
    </div>
    <div class="scene">
      {#if topSites.length}
        <div class="top">{#each topSites as site (site.id)}{@render tree(site)}{/each}</div>
      {/if}
      {#each bottomSites as site (site.id)}{@render tree(site)}{/each}
    </div>
  </div>
</div>

<style>
  .wrap { overflow: auto; }
  .map { position: relative; width: max-content; min-width: 100%; padding: 26px 28px 40px; }
  .scene { position: relative; z-index: 2; display: flex; flex-direction: column; align-items: center; gap: 44px; }
  .top { display: flex; flex-wrap: wrap; justify-content: center; align-items: flex-start; gap: 34px; }

  .tree {
    display: flex; flex-direction: column; align-items: center; gap: 40px;
    padding: 18px 16px 24px; border: 1px solid var(--line); border-radius: 16px; background: rgba(255, 255, 255, 0.012);
  }
  .tree.bottom { border-style: dashed; border-color: rgba(179, 107, 255, 0.34); background: rgba(179, 107, 255, 0.03); min-width: min(720px, 100%); }
  .tlabel { font-size: 12.5px; font-weight: 700; margin: 0 0 -14px; }
  .level { display: flex; justify-content: center; gap: 18px; flex-wrap: nowrap; }

  .node {
    position: relative; width: 176px; text-align: left; font: inherit; color: var(--text);
    display: flex; flex-direction: column; background: var(--panel); border: 1px solid var(--line);
    border-radius: var(--radius); padding: 11px 22px 11px 44px; cursor: pointer; transition: 0.15s;
    box-shadow: 0 1px 2px rgba(0, 0, 0, 0.3);
  }
  .node:hover, .node:focus-visible { border-color: var(--accent); transform: translateY(-1px); outline: none; }
  .ic { position: absolute; left: 11px; top: 50%; transform: translateY(-50%); width: 22px; height: 22px; color: var(--muted); }
  .ic :global(svg) { width: 100%; height: 100%; display: block; }
  .nm { font-size: 12.5px; font-weight: 620; line-height: 1.25; }
  .meta { font-size: 10.5px; color: var(--muted); margin-top: 2px; line-height: 1.3; }
  .live { font-size: 10px; margin-top: 3px; color: var(--muted); min-height: 12px; }
  .sdot { position: absolute; right: 9px; top: 9px; width: 9px; height: 9px; border-radius: 50%; background: var(--grey); transition: 0.3s; }
  .sdot.online { background: var(--green); } .sdot.down { background: var(--red); }
  .sdot.unknown { background: var(--amber); } .sdot.static { background: var(--blue); }
  .node.dim { opacity: 0.3; }
  .node.hl { border-color: var(--accent); box-shadow: 0 0 0 2px rgba(74, 168, 255, 0.28); }
  .node.hub { border-color: rgba(74, 168, 255, 0.4); }
  .node.ts-node { border-style: dashed; border-color: rgba(179, 107, 255, 0.55); background: rgba(179, 107, 255, 0.08); }
  .node.ts-node .ic { color: var(--ts); }

  .edges { position: absolute; inset: 0; z-index: 1; pointer-events: none; }
  .edge { fill: none; stroke-width: 2.2; opacity: 0.72; transition: 0.15s; }
  .edge.cable { stroke: var(--cable); }
  .edge.wifi { stroke: var(--wifi); stroke-dasharray: 7 5; }
  .edge.internet { stroke: var(--net); stroke-dasharray: 2 5; stroke-width: 3; }
  .edge.tailscale { stroke: var(--ts); stroke-dasharray: 9 6; opacity: 0.55; }
  .edge.dim { opacity: 0.1; } .edge.hl { opacity: 1; stroke-width: 3.4; }

  .labels { position: absolute; inset: 0; z-index: 2; pointer-events: none; }
  .elabel {
    position: absolute; transform: translate(-50%, -50%); display: inline-flex; align-items: center; gap: 4px;
    background: var(--bg); border: 1px solid var(--line); color: var(--text); font-size: 10px;
    padding: 2px 7px 2px 5px; border-radius: 20px; white-space: nowrap; font-weight: 500;
  }
  .elabel.dim { opacity: 0.14; } .elabel.hl { border-color: var(--accent); }

  /* Narrow screens: stack the sites, let each row of children wrap into as
     many columns as fit (two on a phone), and keep the map inside the
     viewport. Lines and labels are measured from the DOM, so they follow. */
  @media (max-width: 760px) {
    .map { width: auto; padding: 18px 10px 30px; }
    .scene { align-items: stretch; gap: 32px; }
    .top { flex-direction: column; align-items: stretch; gap: 24px; }
    .tree { padding: 16px 12px 22px; gap: 38px; }
    .tree.bottom { min-width: 0; }
    .level { align-self: stretch; flex-wrap: wrap; gap: 38px 10px; }
    .node { width: calc(50% - 5px); max-width: 176px; min-width: 140px; padding-left: 40px; }
    .ic { left: 10px; }
  }
</style>
