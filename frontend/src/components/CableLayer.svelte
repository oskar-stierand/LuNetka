<script>
  // The hanging cables of the wiring mode, drawn over the cards on a canvas the size of the
  // viewport (sharp at every zoom). The physics is lib/rope.js; it runs only while something
  // moves, then the picture stands still until `wake()` or a change of the props.
  import { onDestroy, untrack } from 'svelte';
  import { DROP, N, makeRope, ropeLength, settle, stepRope } from '../lib/rope.js';

  // cables: [{id, a: {x, y}, b: {x, y}, look, off}] plugged at both ends, in map pixels
  // held: {id, end: 'a' | 'b', fixed: {x, y}, look} the one in hand; its `end` follows free()
  // free(): {x, y} in map pixels, asked in every frame · ontick(dt): before each frame while held
  // place(): {k, x, y} the map layer's zoom and corner in the viewport · cam: redraw when it changes
  let { cables = [], held = null, free, ontick = null, place, cam } = $props();

  let canvas;
  const ropes = new Map(); // id → {pts, a, b, look, off, held}
  const falling = []; // dropped cables: {pts, look, len, t}
  const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const REST = 0.04; // px in a step: at rest
  const MAX_SWING = 4; // s: a rope that trembles forever is stopped
  let raf = 0;
  let last = 0;
  let awake = 0;
  let quiet = 0;
  // The map layer moves to a new zoom in a 180 ms transition (`.map.smooth` in TopologyMap) and
  // place() reads where it is right now: keep drawing until it has arrived, with some margin.
  const MOVE_MS = 260;
  let moveUntil = 0;

  export function wake() {
    awake = 0;
    quiet = 0;
    if (raf) return;
    last = performance.now();
    raf = requestAnimationFrame(frame);
  }

  /** The cable hanging at a point (map pixels) within `radius`, or null. */
  export function at(x, y, radius) {
    let best = null;
    let dist = radius;
    for (const r of ropes.values()) {
      for (let i = 1; i < N; i++) {
        const p = r.pts[i - 1];
        const q = r.pts[i];
        const len = (q.x - p.x) ** 2 + (q.y - p.y) ** 2 || 1;
        const s = Math.max(0, Math.min(1, ((x - p.x) * (q.x - p.x) + (y - p.y) * (q.y - p.y)) / len));
        const d = Math.hypot(p.x + s * (q.x - p.x) - x, p.y + s * (q.y - p.y) - y);
        if (d < dist) { dist = d; best = r.id; }
      }
    }
    return best;
  }

  $effect(() => {
    cables; held;
    untrack(sync);
  });
  $effect(() => {
    cam.k; cam.x; cam.y;
    moveUntil = performance.now() + MOVE_MS;
    wake();
  });
  onDestroy(() => cancelAnimationFrame(raf));

  function sync() {
    const seen = new Set();
    for (const c of cables) {
      seen.add(c.id);
      const r = ropes.get(c.id);
      if (r) Object.assign(r, { a: c.a, b: c.b, look: c.look, off: c.off, end: null });
      else {
        const rope = { ...c, end: null, pts: makeRope(c.a, c.b) };
        // the mode opens with cables already hanging, not falling into place all at once
        settle(rope.pts, c.a, c.b, ropeLength(c.a, c.b));
        ropes.set(c.id, rope);
      }
    }
    if (held) {
      seen.add(held.id);
      const p = free();
      const [a, b] = held.end === 'a' ? [p, held.fixed] : [held.fixed, p];
      const r = ropes.get(held.id);
      if (r) Object.assign(r, { a, b, end: held.end, look: held.look, off: false });
      else ropes.set(held.id, { id: held.id, a, b, end: held.end, look: held.look, pts: makeRope(a, b) });
    }
    for (const [id, r] of ropes) {
      if (seen.has(id)) continue;
      ropes.delete(id);
      if (r.end && !still) falling.push({ pts: r.pts, look: r.look, len: ropeLength(r.pts[0], r.pts[N - 1]), t: 0 });
    }
    wake();
  }

  function frame(now) {
    raf = 0;
    const dt = Math.min(0.033, (now - last) / 1000);
    last = now;
    awake += dt;
    if (held) ontick?.(dt);
    let fastest = 0;
    for (const r of ropes.values()) {
      if (r.end) r[r.end] = free();
      const len = ropeLength(r.a, r.b, !!r.end);
      if (still) settle(r.pts, r.a, r.b, len);
      else for (let i = 0; i < 2; i++) fastest = Math.max(fastest, stepRope(r.pts, r.a, r.b, len, dt / 2));
    }
    for (let i = falling.length - 1; i >= 0; i--) {
      const f = falling[i];
      f.t += dt;
      if (f.t > DROP) falling.splice(i, 1);
      else for (let j = 0; j < 2; j++) stepRope(f.pts, null, null, f.len, dt / 2);
    }
    draw();
    quiet = fastest < REST ? quiet + 1 : 0;
    if (held || falling.length || now < moveUntil || (quiet < 6 && awake < MAX_SWING)) raf = requestAnimationFrame(frame);
  }

  function draw() {
    const ctx = canvas?.getContext('2d');
    if (!ctx) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }
    const css = getComputedStyle(canvas);
    const color = (look) => css.getPropertyValue(`--${{ fiber: 'fiber', wifi: 'wifi', mesh: 'mesh', internet: 'net' }[look] || 'cable'}`).trim();
    const { k, x, y } = place();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.setTransform(dpr * k, 0, 0, dpr * k, dpr * x, dpr * y);
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    const all = [...ropes.values()];
    for (const r of all) if (!r.end) cable(ctx, r, color(r.look), r.off ? 0.4 : held ? 0.55 : 1);
    for (const f of falling) cable(ctx, f, color(f.look), 1 - f.t / DROP);
    for (const r of all) if (r.end) cable(ctx, r, color(r.look), 1); // the one in hand on top
  }

  function cable(ctx, r, color, alpha) {
    ctx.globalAlpha = Math.max(0, alpha);
    stroke(ctx, r.pts, 3, 'rgba(0, 0, 0, 0.4)', 3.6); // cast shadow
    stroke(ctx, r.pts, 0, color, 3);
    stroke(ctx, r.pts, -0.7, 'rgba(255, 255, 255, 0.28)', 0.9); // sheen
    plug(ctx, r.pts[0], r.pts[1], color);
    plug(ctx, r.pts[N - 1], r.pts[N - 2], color);
    ctx.globalAlpha = 1;
  }

  function stroke(ctx, pts, off, style, width) {
    ctx.beginPath();
    ctx.moveTo(pts[0].x, pts[0].y + off);
    for (let i = 1; i < N - 1; i++) {
      ctx.quadraticCurveTo(pts[i].x, pts[i].y + off, (pts[i].x + pts[i + 1].x) / 2, (pts[i].y + pts[i + 1].y) / 2 + off);
    }
    ctx.lineTo(pts[N - 1].x, pts[N - 1].y + off);
    ctx.strokeStyle = style;
    ctx.lineWidth = width;
    ctx.stroke();
  }

  // a colored boot and the metal end that goes into the port
  function plug(ctx, p, q, color) {
    ctx.save();
    ctx.translate(p.x, p.y);
    ctx.rotate(Math.atan2(p.y - q.y, p.x - q.x));
    ctx.fillStyle = color;
    ctx.fillRect(-10, -2.7, 7, 5.4);
    ctx.fillStyle = '#b9bcc0';
    ctx.fillRect(-3.5, -2, 6, 4);
    ctx.restore();
  }
</script>

<canvas bind:this={canvas} aria-hidden="true"></canvas>

<style>
  canvas { position: absolute; inset: 0; width: 100%; height: 100%; z-index: 4; pointer-events: none; }
</style>
