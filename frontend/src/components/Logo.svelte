<script>
  // LuNetka mark: a crescent moon (Luna) with a small network of three linked
  // nodes in its bite. Blue → violet: the cable and Tailscale colours of the map.
  // Same drawing as public/favicon.svg.
  let { size = 30 } = $props();
  const uid = `ln${Math.random().toString(36).slice(2, 8)}`;
</script>

<svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
  <defs>
    <linearGradient id="{uid}g" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#4aa8ff" /><stop offset="1" stop-color="#b36bff" />
    </linearGradient>
    <mask id="{uid}m"><rect width="32" height="32" fill="#fff" /><circle cx="21.5" cy="11" r="9.5" fill="#000" /></mask>
  </defs>
  <circle cx="15" cy="17" r="12.5" fill="url(#{uid}g)" mask="url(#{uid}m)" />
  <path d="M17.5 7.5L26 9.5M26 9.5L22.5 16.5M22.5 16.5L17.5 7.5" stroke="url(#{uid}g)" stroke-width="1.6" stroke-linecap="round" fill="none" />
  <g fill="#e8f1ff">
    <circle cx="17.5" cy="7.5" r="2.1" /><circle cx="26" cy="9.5" r="2.1" /><circle cx="22.5" cy="16.5" r="2.1" />
  </g>
</svg>
