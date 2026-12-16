<script>
  // The mark: a watchtower ("hláska") with battlements. Its window is a network
  // node and signal waves go out from the top to both sides: the tower that
  // keeps watch and reports outages. Blue → violet: the cable and Tailscale
  // colours of the map. Same drawing as public/favicon.svg.
  let { size = 30 } = $props();
  const uid = `ln${Math.random().toString(36).slice(2, 8)}`;
</script>

<svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
  <defs>
    <linearGradient id="{uid}g" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#4aa8ff" /><stop offset="1" stop-color="#b36bff" />
    </linearGradient>
  </defs>
  <path d="M10.6 30L12.4 13H19.6L21.4 30Z" fill="url(#{uid}g)" />
  <path d="M11 13.6V6.5H13.6V8.8H14.9V6.5H17.1V8.8H18.4V6.5H21V13.6Z" fill="url(#{uid}g)" />
  <circle cx="16" cy="19.5" r="2.1" fill="#e8f1ff" />
  <g stroke="url(#{uid}g)" stroke-width="1.6" stroke-linecap="round" fill="none">
    <path d="M23.2 7.4A7.5 7.5 0 0 1 23.2 15.6" /><path d="M26.1 4.9A11 11 0 0 1 26.1 18.1" />
    <path d="M8.8 7.4A7.5 7.5 0 0 0 8.8 15.6" /><path d="M5.9 4.9A11 11 0 0 0 5.9 18.1" />
  </g>
</svg>
