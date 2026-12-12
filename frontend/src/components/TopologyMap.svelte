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
    size = { w: mapEl.scrollWidth, h: mapEl.scrollHeight };
    const centre = (el) => {
      const r = el.getBoundingClientRect();
      return { x: r.left - mr.left + r.width / 2, y: r.top - mr.top + r.height / 2 };
    };
    lines = view.edges
      .filter((e) => cardEls[e.a] && cardEls[e.b])
      .map((e) => {
        const p = centre(cardEls[e.a]);
        const q = centre(cardEls[e.b]);
        return { ...e, x1: p.x, y1: p.y, x2: q.x, y2: q.y };
      });
  }

  $effect(() => {
    view; // re-measure whenever the topology changes
    tick().then(measure);
  });

  onMount(() => {
    const ro = new ResizeObserver(() => measure());
    ro.observe(mapEl);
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
        <span class="elabel {edgeClass(e)}" style="left:{(e.x1 + e.x2) / 2}px; top:{(e.y1 + e.y2) / 2}px">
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
</style>
