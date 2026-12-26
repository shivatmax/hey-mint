/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md. */
/* The search pages: a clip plays while you can see it. A click pauses it. With Reduce Motion it gets controls instead.
   Copy puts the install line on the clipboard; the Install buttons are install.js. */
(function () {
  'use strict';
  document.querySelectorAll('[data-copy]').forEach(function (b) {
    b.addEventListener('click', async function () {
      var line = b.parentElement.querySelector('code');
      try { await navigator.clipboard.writeText(line.textContent); b.textContent = 'Copied'; }
      catch (e) { getSelection().selectAllChildren(line); b.textContent = 'Selected'; }
      setTimeout(function () { b.textContent = 'Copy'; }, 2400);
    });
  });
  var clips = document.querySelectorAll('.clip video');
  if (!('IntersectionObserver' in window) || matchMedia('(prefers-reduced-motion: reduce)').matches) {
    clips.forEach(function (v) { v.controls = true; });
    return;
  }
  var seen = new IntersectionObserver(function (items) {
    items.forEach(function (i) {
      if (!i.isIntersecting) i.target.pause();
      else if (!i.target.dataset.held) i.target.play().catch(function () { i.target.controls = true; });
    });
  }, { threshold: .4 });
  clips.forEach(function (v) {
    v.tabIndex = 0;
    function flip() {
      if (v.paused) { delete v.dataset.held; v.play(); } else { v.dataset.held = '1'; v.pause(); }
    }
    v.addEventListener('click', flip);
    v.addEventListener('keydown', function (e) { if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); flip(); } });
    seen.observe(v);
  });
})();
