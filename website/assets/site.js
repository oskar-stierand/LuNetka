// LuNetka website: copy buttons, support options that are not filled in yet stay hidden,
// the language menu closes when you click elsewhere, and screenshots open enlarged.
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
