// LuNetka website: copy buttons, and support options that are not filled in yet stay hidden.
(() => {
  const label = document.documentElement.lang === 'cs' ? ['Kopírovat', 'Zkopírováno'] : ['Copy', 'Copied'];

  document.querySelectorAll('[data-copy]').forEach((btn) => {
    btn.textContent = label[0];
    btn.addEventListener('click', async () => {
      const src = document.getElementById(btn.dataset.copy);
      // only the commands, not the "$ " prompts or comments shown for reading
      const text = [...src.querySelectorAll('.c')].map((e) => e.textContent).join('\n') || src.textContent.trim();
      try {
        await navigator.clipboard.writeText(text);
        btn.textContent = label[1]; btn.classList.add('done');
        setTimeout(() => { btn.textContent = label[0]; btn.classList.remove('done'); }, 1800);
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
})();
