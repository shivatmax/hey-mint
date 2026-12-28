// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
/* The yellow Install buttons, on the front page and the search pages. A click copies the line for Terminal and says what to do
   with it (a page can't open Terminal by itself). The app as a file is one link further down. Not on a Mac: the page's address
   instead. Without this script the buttons go to #get, where the line is too. */
(() => {
  const onMac = /Mac/.test(navigator.platform) && navigator.maxTouchPoints < 2;
  const LINE = 'curl -fsSL https://hey-mint.pages.dev/install.sh | bash', PAGE = 'https://hey-mint.pages.dev/';
  const box = document.createElement('dialog');
  box.className = 'get-box';
  box.setAttribute('aria-labelledby', 'get-title');
  box.innerHTML = `<button type="button" class="get-x">Close</button>
<h2 id="get-title" tabindex="-1"></h2>
<div class="cmd"><code>${onMac ? LINE : PAGE}</code><button type="button">Copy</button></div>` + (onMac ? `
<ol><li>Open Terminal: press <kbd>⌘ Space</kbd>, type <b>Terminal</b>, press <kbd>Return</kbd>.</li>
<li>Press <kbd>⌘ V</kbd>, then <kbd>Return</kbd>.</li>
<li>Hey Mint opens. In its welcome window, add a free Gemini API key or press <b>Run on this Mac</b>. Then say “Hey Mint”.</li></ol>
<p>It checks the download and puts Hey Mint in Applications. <a href="${PAGE}install.sh" target="_blank" rel="noopener">Read the script</a></p>
<p>Rather not use Terminal? <a href="https://github.com/shivatmax/hey-mint/releases/latest" data-download>Download the app</a> and drag it to Applications. macOS then wants one extra yes: <b>Open Anyway</b> in Privacy &amp; Security.</p>`
    : '<p>Hey Mint needs a Mac with Apple silicon and macOS 14.2 or later. Open this address there.</p>');
  document.body.append(box);
  const title = box.querySelector('h2'), code = box.querySelector('code'), again = box.querySelector('.cmd button');

  async function copy() {
    let copied = true;
    try { await navigator.clipboard.writeText(code.textContent); } catch { copied = false; }
    if (!copied) getSelection().selectAllChildren(code);
    title.textContent = !copied ? onMac ? 'Press ⌘C to copy this line.' : 'Copy this address.' : onMac ? 'Copied. Now paste it in Terminal.' : 'Copied. Open it on your Mac.';
    again.textContent = copied ? 'Copied' : 'Copy';
  }
  again.addEventListener('click', copy);
  box.querySelector('.get-x').addEventListener('click', () => box.close());
  // A click beside the box closes it: not one on its own empty edges, the end of selecting the line, or a double click on Install.
  const beside = e => { const r = box.getBoundingClientRect(); return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom; };
  let from = false;
  box.addEventListener('pointerdown', e => { from = e.target === box && beside(e); });
  box.addEventListener('click', e => { if (from && e.detail < 2 && e.target === box && beside(e)) box.close(); });
  document.querySelectorAll('[data-install]').forEach(b => b.addEventListener('click', e => {
    if (e.metaKey || e.ctrlKey || e.shiftKey) return;
    e.preventDefault();
    title.textContent = onMac ? 'Install Hey Mint' : 'Hey Mint lives on a Mac.';
    if (!box.open) box.showModal();
    title.focus();
    copy();
  }));

  // Downloads go straight to the disk image. GitHub is asked for its address only when someone reaches for one.
  const links = document.querySelectorAll('[data-download]');
  let asked;
  const resolve = () => asked ||= fetch('https://api.github.com/repos/shivatmax/hey-mint/releases/latest').then(r => r.json()).then(r => {
    const dmg = r.assets?.find(a => a.name.endsWith('.dmg'))?.browser_download_url;
    if (/^https:\/\/github\.com\/shivatmax\/hey-?mint\//.test(dmg)) links.forEach(a => { a.href = dmg; });
  }).catch(() => {});
  if (onMac) links.forEach(a => ['pointerenter', 'focus'].forEach(t => a.addEventListener(t, resolve, {once: true})));
})();
