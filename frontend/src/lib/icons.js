// SVG icons (inline strings, rendered with {@html}). Node types match NODE_TYPES in backend/schema.py.
export const NODE_ICONS = {
  internet:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18"/></svg>',
  modem5g:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M5 20c-3-4-3-10 0-14M19 20c3-4 3-10 0-14M8 17c-1.6-2.4-1.6-5.6 0-8M16 17c1.6-2.4 1.6-5.6 0-8"/><circle cx="12" cy="13" r="1.6" fill="currentColor" stroke="none"/></svg>',
  router:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="3" y="13" width="18" height="7" rx="1.5"/><path d="M7 16.5h.01M11 16.5h.01"/><path d="M8 10l-2-3M16 10l2-3M12 10V6"/></svg>',
  switch:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="3" y="8" width="18" height="8" rx="1.5"/><path d="M6 12h.01M9 12h.01M12 12h.01M15 12h.01M18 12h.01"/></svg>',
  ap:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M12 19v-6"/><path d="M7.5 11a6 6 0 019 0M4.5 8.5a10 10 0 0115 0"/><circle cx="12" cy="19" r="1.4" fill="currentColor" stroke="none"/></svg>',
  hub:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M4 11l8-6 8 6"/><path d="M6 10v9h12v-9"/><circle cx="12" cy="14" r="2" fill="currentColor" stroke="none"/><path d="M12 11v1M12 16v1"/></svg>',
  nas:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="4" y="4" width="16" height="7" rx="1.5"/><rect x="4" y="13" width="16" height="7" rx="1.5"/><path d="M7.5 7.5h.01M7.5 16.5h.01"/></svg>',
  pi:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="7" y="7" width="10" height="10" rx="1.5"/><path d="M10 7V4M14 7V4M10 20v-3M14 20v-3M7 10H4M7 14H4M20 10h-3M20 14h-3"/></svg>',
  desktop:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="3" y="4" width="18" height="12" rx="1.5"/><path d="M9 20h6M12 16v4"/></svg>',
  laptop:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="4" y="5" width="16" height="10" rx="1.5"/><path d="M2 19h20"/></svg>',
  tv:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="2.5" y="5" width="19" height="12" rx="1.5"/><path d="M8 21h8M12 17v4"/><path d="M8.5 2.5L12 5l3.5-2.5"/></svg>',
  streamer:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="4" y="6" width="16" height="11" rx="3.2"/><path d="M8 19.5h8" opacity=".6"/><text x="12" y="14.6" text-anchor="middle" font-size="6.2" font-weight="700" font-family="-apple-system,system-ui,sans-serif" fill="currentColor" stroke="none">tv</text></svg>',
  speaker:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="6" y="3" width="12" height="18" rx="2.5"/><circle cx="12" cy="14.5" r="3.4"/><circle cx="12" cy="7" r="1.3"/></svg>',
  printer:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M7 8V3.5h10V8"/><rect x="3.5" y="8" width="17" height="9" rx="1.5"/><path d="M7 14h10v6.5H7z"/><path d="M17 11h.01"/></svg>',
  appliance:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="4.5" y="3" width="15" height="18" rx="2"/><path d="M4.5 7.5h15M7.5 5.3h.01M10 5.3h.01"/><circle cx="12" cy="14" r="4"/><path d="M8.6 14.6c1.2-.9 2.2-.9 3.4 0s2.2.9 3.4 0"/></svg>',
  phone:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="7" y="3" width="10" height="18" rx="2"/><path d="M11 18h2"/></svg>',
  vm:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="3" y="4" width="18" height="13" rx="1.5" stroke-dasharray="3 2"/><rect x="8" y="8" width="8" height="5" rx="1"/><path d="M8 20.5h8"/></svg>',
  container:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M12 3l8.5 4.5v9L12 21l-8.5-4.5v-9z"/><path d="M3.5 7.5L12 12l8.5-4.5M12 12v9"/></svg>',
  pangolin:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><path d="M4 20v-7a8 8 0 0 1 16 0v7"/><path d="M9 20v-6a3 3 0 0 1 6 0v6"/><path d="M2.5 20h19"/></svg>',
  tailscale:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><circle cx="6" cy="6" r="1.6"/><circle cx="12" cy="6" r="1.6"/><circle cx="18" cy="6" r="1.6"/><circle cx="6" cy="18" r="1.6"/><circle cx="12" cy="18" r="1.6"/><circle cx="18" cy="18" r="1.6"/><circle cx="12" cy="12" r="2.2" fill="currentColor" stroke="none"/></svg>',
  server:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="4" y="3" width="16" height="5" rx="1.2"/><rect x="4" y="10" width="16" height="5" rx="1.2"/><rect x="4" y="17" width="16" height="4" rx="1.2"/><path d="M7.5 5.5h.01M7.5 12.5h.01"/></svg>',
  other:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="4" y="4" width="16" height="16" rx="3"/><circle cx="12" cy="12" r="2.2"/></svg>'
};

export const LINK_ICONS = {
  cable:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="6" y="8" width="12" height="10" rx="1.5"/><path d="M9 8V5h6v3M9 18v2.5M15 18v2.5M9.5 11v3M12 11v3M14.5 11v3"/></svg>',
  fiber:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="3" fill="currentColor" stroke="none"/></svg>',
  wifi:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M5 10a10 10 0 0114 0M8 13a6 6 0 018 0"/><circle cx="12" cy="16.5" r="1.3" fill="currentColor" stroke="none"/></svg>',
  mesh:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M12 6L5.5 17M12 6l6.5 11M5.5 17h13"/><circle cx="12" cy="5.5" r="2.4" fill="currentColor" stroke="none"/><circle cx="5.5" cy="17.5" r="2.4" fill="currentColor" stroke="none"/><circle cx="18.5" cy="17.5" r="2.4" fill="currentColor" stroke="none"/></svg>',
  internet:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9"><path d="M6 18c-2.5-3-2.5-9 0-12M18 18c2.5-3 2.5-9 0-12"/><circle cx="12" cy="12" r="1.4" fill="currentColor" stroke="none"/></svg>',
  virtual:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="4" y="4" width="16" height="16" rx="2" stroke-dasharray="3 2.4"/><rect x="9" y="9" width="6" height="6" rx="1"/></svg>',
  pangolin:'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 20v-7a8 8 0 0 1 16 0v7"/><path d="M9 20v-6a3 3 0 0 1 6 0v6"/><path d="M2.5 20h19"/></svg>',
  tailscale:'<svg viewBox="0 0 24 24" fill="currentColor"><circle cx="6" cy="7" r="2"/><circle cx="12" cy="7" r="2"/><circle cx="18" cy="7" r="2"/><circle cx="6" cy="13" r="2"/><circle cx="12" cy="13" r="2"/><circle cx="18" cy="13" r="2"/></svg>'
};
