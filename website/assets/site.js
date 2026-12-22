// LuNetka website: copy buttons, the Home Assistant address field, support options that
// are not filled in yet stay hidden, the language menu closes when you click elsewhere,
// and screenshots open enlarged.
// Everything works without this file too: the links then open the image itself.
(() => {
  const done = document.body.dataset.copyDone || 'Copied';

  document.querySelectorAll('[data-copy]').forEach((btn) => {
    const label = btn.textContent;
    btn.addEventListener('click', async () => {
      const src = document.getElementById(btn.dataset.copy);
      // only the commands, not the "$ " prompts or comments shown for reading
      const text = [...src.querySelectorAll('.c')].map((e) => e.textContent).join('\n') || src.textContent.trim();
      try {
        await navigator.clipboard.writeText(text);
        btn.textContent = done; btn.classList.add('done');
        setTimeout(() => { btn.textContent = label; btn.classList.remove('done'); }, 1800);
      } catch { /* clipboard blocked: the text can still be selected by hand */ }
    });
  });

  // Home Assistant: open the app's page straight in the visitor's own Home Assistant
  // (<address>/_my_redirect/supervisor_app?…, the same redirect My Home Assistant uses).
  // The address stays in this browser (localStorage) and is never sent to lunetka.com.
  const ha = document.getElementById('ha-direct');
  if (ha) {
    const input = ha.querySelector('input');
    const target = ha.querySelector('.ha-target');
    const KEY = 'lunetka.ha-url';
    const link = (origin) => `${origin}/_my_redirect/supervisor_app?app=${encodeURIComponent(ha.dataset.app)}`
      + `&repository_url=${encodeURIComponent(ha.dataset.repo)}`;
    const show = () => {
      const raw = input.value.trim();
      const origin = haOrigin(raw);
      target.classList.toggle('bad', Boolean(raw) && !origin);
      target.textContent = !raw ? '' : origin ? `${ha.dataset.opens} ${origin}` : ha.dataset.invalid;
      return origin;
    };
    try { input.value = localStorage.getItem(KEY) || ''; } catch { /* storage blocked */ }
    show();
    input.addEventListener('input', show);
    ha.addEventListener('submit', (e) => {
      e.preventDefault();
      const origin = show();
      if (!origin) { input.focus(); return; }
      try { localStorage.setItem(KEY, origin); } catch { /* storage blocked */ }
      window.open(link(origin), '_blank', 'noopener');
    });
    ha.hidden = false;
  }

  // A support card shows only when its link or address is set in the HTML.
  document.querySelectorAll('[data-hide-empty]').forEach((card) => {
    const link = card.querySelector('a[data-support]');
    const addr = card.querySelector('code[data-support]');
    const empty = (link && !link.getAttribute('href')) || (addr && !addr.textContent.trim());
    card.hidden = Boolean(empty);
  });

  // The language menu (<details>): close it on a click outside or on Esc.
  const langs = document.querySelector('details.langs');
  if (langs) {
    document.addEventListener('click', (e) => { if (langs.open && !langs.contains(e.target)) langs.open = false; });
    langs.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && langs.open) { langs.open = false; langs.querySelector('summary').focus(); }
    });
  }

  // Lightbox: a screenshot link opens the image in a modal <dialog>. It closes on a
  // click anywhere, on the × button or on Esc (the dialog's own), and gives focus back.
  const box = document.querySelector('dialog.lightbox');
  if (!box || typeof box.showModal !== 'function') return;
  const big = box.querySelector('img');
  let opener = null;
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');

  document.querySelectorAll('a.zoom').forEach((a) => {
    a.addEventListener('click', (e) => {
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return; // a new tab stays a new tab
      e.preventDefault();
      const img = a.querySelector('img');
      opener = a;
      big.src = reduced.matches && a.dataset.static ? a.dataset.static : a.getAttribute('href');
      big.alt = img ? img.alt : '';
      box.showModal();
      box.querySelector('.lb-close').focus();
    });
  });
  box.addEventListener('click', () => box.close());
  box.addEventListener('close', () => {
    big.removeAttribute('src');
    if (opener) opener.focus();
  });
})();

// The address of a Home Assistant as people type it → its origin, or null.
// "homeassistant.local", "192.168.1.5" or "homeassistant" → http://…:8123 (the default
// port); a domain name without a scheme → https:// (a Nabu Casa or reverse-proxy address);
// a full URL keeps its scheme and port; a path (/lovelace/0) is dropped.
function haOrigin(raw) {
  let s = raw.trim();
  if (!s || /\s/.test(s)) return null;
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(s)) {
    if (s.includes('@')) return null; // "name@host" would open the host after the @
    let host;
    try { host = new URL(`http://${s}`).hostname; } catch { return null; }
    if (!/^(\[[0-9a-f:.]+\]|[a-z0-9._-]+)$/i.test(host)) return null;
    host = host.replace(/\.$/, ''); // "homeassistant.local." is the same host
    // an address (not "cafe.de", which is hex letters too), a .local name or a bare name
    const local = /^\d{1,3}(\.\d{1,3}){3}$/.test(host) || host.startsWith('[') || host.endsWith('.local') || !host.includes('.');
    // a port that was typed stays, also :80, which URL drops as the default
    const typedPort = /:\d+$/.test(s.split(/[/?#]/)[0]);
    s = `${local ? 'http' : 'https'}://${s}`;
    try {
      const u = new URL(s);
      u.hostname = host;
      if (local && !typedPort) u.port = '8123';
      return u.origin;
    } catch { return null; }
  }
  try {
    const u = new URL(s);
    return /^https?:$/.test(u.protocol) && /^(\[[0-9a-f:.]+\]|[a-z0-9.-]+)$/i.test(u.hostname) ? u.origin : null;
  } catch { return null; }
}
