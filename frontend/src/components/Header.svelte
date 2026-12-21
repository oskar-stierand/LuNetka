<script>
  import { onMount, tick } from 'svelte';
  import { t } from '../lib/i18n.svelte.js';
  import { headerLayout, menuActions, visibleActions } from '../lib/header.js';
  import LanguageSwitcher from './LanguageSwitcher.svelte';
  import Logo from './Logo.svelte';

  /** title: the network's name; live: null = not polling (yet), true = last status
   *  fetch ok, false = API unreachable.
   *  actions: the header buttons, in order: { id, icon, label, onclick, primary?,
   *  expanded?, badge?, aria?, iconOnly? }. `primary` ones stay visible on a narrow
   *  header, the rest go into the ☰ menu; `iconOnly` never shows its text (the bell);
   *  an action without an icon always shows its text (Log in). */
  let { title = '', live = null, time = '', polling = false, actions = [] } = $props();

  // the layout that fits (lib/header.js): measured on hidden copies of each variant
  let layout = $state({ mode: 'full', titleBelow: false, claim: true });
  let menuOpen = $state(false);
  let bar, meter, menuBtn, menuEl;

  const shown = $derived(visibleActions(actions, layout.mode));
  const inMenu = $derived(menuActions(actions, layout.mode));
  const primaries = $derived(actions.filter((a) => a.primary));

  function measure() {
    if (!bar || !meter) return;
    const cs = getComputedStyle(bar);
    const w = (sel) => meter.querySelector(sel)?.getBoundingClientRect().width ?? 0;
    const next = headerLayout({
      avail: bar.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight),
      gap: parseFloat(cs.columnGap) || 0,
      brand: w('.m-brand'),
      title: title ? Math.ceil(w('.m-title')) + 1 : 0,
      right: { full: w('.m-full'), icons: w('.m-icons'), menu: w('.m-menu') },
    });
    if (next.mode !== layout.mode || next.titleBelow !== layout.titleBelow || next.claim !== layout.claim) layout = next;
    if (next.mode !== 'menu') menuOpen = false;
  }

  onMount(() => {
    const ro = new ResizeObserver(() => measure());
    ro.observe(bar);
    for (const el of meter.children) ro.observe(el); // text, language and fonts change the widths
    measure();
    return () => ro.disconnect();
  });

  // the menu closes on a click outside, on Esc (focus back to ☰) and after a choice
  $effect(() => {
    if (!menuOpen) return;
    const away = (e) => { if (!menuEl?.contains(e.target) && !menuBtn?.contains(e.target)) menuOpen = false; };
    const esc = (e) => { if (e.key === 'Escape') { menuOpen = false; menuBtn?.focus(); } };
    document.addEventListener('pointerdown', away);
    document.addEventListener('keydown', esc);
    tick().then(() => menuEl?.querySelector('button, select')?.focus());
    return () => { document.removeEventListener('pointerdown', away); document.removeEventListener('keydown', esc); };
  });

  function pick(a) {
    menuOpen = false;
    a.onclick();
  }
  const aria = (a) => a.aria || a.label;
</script>

{#snippet snap(compact)}
  {#if polling}
    <span class="snap" class:compact aria-live="polite" title={live === true ? `${t('app.live')} · ${time}` : undefined}>
      {#if live === true}
        {#if compact}<b>●</b>{:else}<b>● {t('app.live')}</b> · {time}{/if}
      {:else if live === false}<span class="off">{compact ? '●' : t('app.offline')}</span>
      {:else}{compact ? '…' : t('app.connecting')}{/if}
    </span>
  {/if}
{/snippet}

{#snippet button(a, icons, tab = 0)}
  <button class="hbtn" class:bell={a.badge !== undefined} type="button" tabindex={tab}
    aria-expanded={a.expanded} aria-label={aria(a)} title={a.label} onclick={a.onclick}>
    {#if a.icon}<span class="ico" aria-hidden="true">{a.icon}</span>{/if}
    {#if !a.icon || (!icons && !a.iconOnly)}<span class="lbl">{a.label}</span>{/if}
    {#if a.badge}<span class="badge" aria-hidden="true">{a.badge}</span>{/if}
  </button>
{/snippet}

{#snippet menuToggle(tab = 0)}
  <button class="hbtn menu-btn" type="button" tabindex={tab} aria-haspopup="true" aria-expanded={tab === 0 ? menuOpen : undefined}
    aria-label={t('app.menu')} title={t('app.menu')} onclick={() => (menuOpen = !menuOpen)}>
    <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 3.5h12v1.5H2zM2 7.25h12v1.5H2zM2 11h12v1.5H2z" /></svg>
  </button>
{/snippet}

<header>
  <div class="bar" class:below={layout.titleBelow} bind:this={bar}>
    <a class="brand" href="#/" aria-label="LuNetka">
      <Logo size={30} />
      <span class="word">
        <b>Lu<span>Netka</span></b>
        {#if layout.claim}<small>{t('app.claim')}</small>{/if}
      </span>
    </a>
    <h1 class="title">{title}</h1>
    <span class="right">
      {@render snap(layout.mode === 'menu')}
      {#each shown as a (a.id)}{@render button(a, layout.mode !== 'full')}{/each}
      {#if layout.mode === 'menu'}
        {@render menuToggle()}
      {:else}
        <LanguageSwitcher />
      {/if}
    </span>
  </div>

  {#if menuOpen && layout.mode === 'menu'}
    <div class="menu" bind:this={menuEl}>
      {#each inMenu as a (a.id)}
        <button type="button" class="item" aria-expanded={a.expanded} onclick={() => pick(a)}>
          <span class="ico" aria-hidden="true">{a.icon ?? ''}</span><span>{a.label}</span>
          {#if a.badge}<span class="badge" aria-hidden="true">{a.badge}</span>{/if}
        </button>
      {/each}
      <div class="lang"><LanguageSwitcher /></div>
    </div>
  {/if}

  <!-- hidden copies of every variant, only to measure what fits (lib/header.js) -->
  <div class="meter" bind:this={meter} aria-hidden="true" inert>
    <span class="m-brand brand"><Logo size={30} /><span class="word"><b>Lu<span>Netka</span></b><small>{t('app.claim')}</small></span></span>
    <span class="m-title title">{title}</span>
    <span class="m-full right">{@render snap(false)}{#each actions as a (a.id)}{@render button(a, false, -1)}{/each}<LanguageSwitcher /></span>
    <span class="m-icons right">{@render snap(false)}{#each actions as a (a.id)}{@render button(a, true, -1)}{/each}<LanguageSwitcher /></span>
    <span class="m-menu right">{@render snap(true)}{#each primaries as a (a.id)}{@render button(a, true, -1)}{/each}{@render menuToggle(-1)}</span>
  </div>
</header>

<style>
  /* brand left, network name centred, actions right; what is shown depends on what
     fits (Header measures, lib/header.js decides): actions with text → icons only →
     the primary icons and a ☰ menu; the name moves to a second row when even that
     leaves it too little room */
  header { position: relative; border-bottom: 1px solid var(--line); }
  .bar {
    padding: 10px 24px;
    display: grid; grid-template-columns: minmax(max-content, 1fr) minmax(0, auto) minmax(max-content, 1fr);
    align-items: center; gap: 8px 18px;
  }
  .bar.below { grid-template-columns: auto minmax(0, 1fr); }
  .bar.below .title { grid-column: 1 / -1; grid-row: 2; font-size: 17px; }
  .brand { display: inline-flex; align-items: center; gap: 10px; color: var(--text); text-decoration: none; justify-self: start; min-width: 0; }
  .word { display: flex; flex-direction: column; line-height: 1.15; min-width: 0; }
  .word b { font-size: 17px; font-weight: 750; letter-spacing: 0.2px; }
  .word b span {
    background: linear-gradient(90deg, #4aa8ff, #b36bff); -webkit-background-clip: text; background-clip: text; color: transparent;
  }
  .word small { color: var(--muted); font-size: 11px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .title { font-size: 18px; margin: 0; font-weight: 650; text-align: center; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; min-width: 0; }
  .right { justify-self: end; display: inline-flex; align-items: center; gap: 8px; white-space: nowrap; }
  .snap { color: var(--muted); font-size: 12px; white-space: nowrap; margin-right: 6px; }
  .snap.compact { margin-right: 0; font-size: 14px; }
  .snap b { color: var(--green); font-weight: 600; }
  .off { color: var(--red); }

  .hbtn {
    position: relative; display: inline-flex; align-items: center; gap: 0.35em;
    background: var(--panel2); color: var(--text); border: 1px solid var(--line); border-radius: 8px;
    padding: 4px 9px; font: inherit; font-size: 12.5px; line-height: 1.4; cursor: pointer; white-space: nowrap;
  }
  .hbtn:hover { border-color: var(--accent); }
  .hbtn[aria-expanded='true'] { border-color: var(--accent); }
  .menu-btn svg { width: 15px; height: 15px; fill: currentColor; display: block; margin: 1px 0; }
  /* the change log's bell: the unread count as a small badge */
  .bell .badge {
    position: absolute; top: -7px; right: -8px; min-width: 16px; height: 16px; padding: 0 4px; border-radius: 8px;
    background: var(--red); color: #fff; font-size: 10px; font-weight: 700; line-height: 16px; text-align: center;
  }

  /* the ☰ menu: under the header at the right edge, above the map (the side
     panels, z 50, still cover it; it closes when one of its items opens them) */
  .menu {
    position: absolute; right: 12px; top: calc(100% + 4px); min-width: 220px; max-width: calc(100% - 24px); z-index: 48;
    background: var(--panel2); border: 1px solid var(--line); border-radius: 10px; padding: 6px;
    box-shadow: 0 10px 30px rgb(0 0 0 / 35%); display: flex; flex-direction: column; gap: 2px;
  }
  .item {
    display: flex; align-items: center; gap: 10px; width: 100%; text-align: left; background: none; border: 0;
    color: var(--text); font: inherit; font-size: 14px; padding: 9px 10px; border-radius: 7px; cursor: pointer;
  }
  .item:hover, .item:focus-visible { background: var(--panel); outline: none; }
  .item[aria-expanded='true'] { color: var(--accent); }
  .item .ico { width: 1.2em; text-align: center; }
  .item .badge { margin-left: auto; background: var(--red); color: #fff; font-size: 11px; font-weight: 700; border-radius: 8px; padding: 0 6px; }
  .menu .lang { border-top: 1px solid var(--line); margin-top: 4px; padding: 8px 10px 4px; }

  /* the measuring copies: laid out at their natural width, never seen or reached */
  .meter { position: absolute; left: 0; top: 0; width: 0; height: 0; overflow: hidden; visibility: hidden; pointer-events: none; }
  .meter > * { position: absolute; left: 0; top: 0; width: max-content; }
  .meter .title { max-width: none; overflow: visible; }

  /* phone: less padding */
  @media (max-width: 760px) {
    .bar { padding: 10px 14px; gap: 8px 10px; }
  }
</style>
