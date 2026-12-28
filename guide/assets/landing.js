// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
/* The landing page. The notch is drawn with the app's own outline (mint/ui/notch.py) and its springs, and the
   page's Mint does what you type: it finds things, points, numbers what can be clicked, clicks, switches the
   lights. That Mint is this small script and nothing more: nothing you type here is sent anywhere. */
(() => {
  const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const wait = ms => new Promise(r => setTimeout(r, reduce ? Math.min(ms, 60) : ms));
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const root = document.documentElement;

  // ---------- the notch: concave ears on top, round corners below, on critically damped springs ----------
  class Island {
    constructor(el, k = 150, open = {e: 19, r: 24}) {
      Object.assign(this, {el, k, open, path: $('.shape path', el), v: {w: 0, h: 0, e: 0, r: 0}, now: null, to: null, centred: false});
    }
    draw() {
      const {w, h} = this.now, e = Math.min(this.now.e, h / 2), r = Math.min(this.now.r, h - e, w / 2), x = this.centred ? -w / 2 : (this.full - w) / 2;
      const p = (a, b) => `${(x + a).toFixed(1)},${b.toFixed(1)}`;
      this.path.setAttribute('d', h < .5 ? '' : `M${p(-e, 0)}Q${p(0, 0)} ${p(0, e)}L${p(0, h - r)}Q${p(0, h)} ${p(r, h)}L${p(w - r, h)}Q${p(w, h)} ${p(w, h - r)}L${p(w, e)}Q${p(w, 0)} ${p(w + e, 0)}Z`);
    }
    go(w, h, o = {}) {
      this.to = {w, h, e: o.e ?? this.open.e, r: o.r ?? this.open.r};
      if (!this.now || o.snap || reduce) { this.now = {...this.to}; this.v = {w: 0, h: 0, e: 0, r: 0}; this.draw(); return; }
      if (!this.running) { this.running = true; this.t = performance.now(); requestAnimationFrame(n => this.step(n)); }
    }
    step(n) {
      const dt = clamp((n - this.t) / 1000, .001, .12), steps = Math.ceil(dt / .008), h = dt / steps, c = 2 * Math.sqrt(this.k);
      this.t = n;
      let still = true;
      for (const q in this.to) for (let i = 0; i < steps; i++) {
        this.v[q] += (this.k * (this.to[q] - this.now[q]) - c * this.v[q]) * h;
        this.now[q] += this.v[q] * h;
        if (Math.abs(this.to[q] - this.now[q]) > .2 || Math.abs(this.v[q]) > 4) still = false;
      }
      if (still) { this.now = {...this.to}; this.running = false; } else requestAnimationFrame(m => this.step(m));
      this.draw();
    }
    // Islands with panes: the outline takes the size of the pane that is on.
    show(name) {
      this.centred = true;
      const panes = $$(':scope > .pane', this.el), pane = panes.find(p => p.dataset.name === name);
      panes.forEach(p => { p.classList.toggle('on', p === pane); p.inert = p !== pane; });
      this.name = name;
      if (pane) this.go(pane.offsetWidth, pane.offsetHeight, name === 'closed' ? {e: 10, r: 16} : {});
    }
  }
  // The two big ones are as large as their content.
  for (const [name, k, e, r] of [['hero', 34, 56, 84], ['start', 40, 44, 72]]) {
    const el = $(`[data-island="${name}"]`), isl = new Island(el, k, {e, r});
    const fit = snap => { isl.full = el.offsetWidth; const s = clamp(isl.full / 1000, .45, 1); isl.go(isl.full, el.offsetHeight, {e: e * s, r: r * s, snap}); };
    let woken = false;
    const wake = () => {
      if (woken) return;
      woken = true; isl.full = el.offsetWidth;
      if (!reduce) { isl.now = {w: Math.min(210, isl.full * .3), h: 30, e: 10, r: 16}; isl.draw(); }
      setTimeout(() => fit(false), reduce ? 0 : name === 'hero' ? 260 : 60);
    };
    if (name === 'hero') wake();
    else {
      isl.full = el.offsetWidth; isl.now = {w: isl.full * .22, h: 60, e: 16, r: 24}; isl.draw();
      new IntersectionObserver((en, o) => { if (en[0].isIntersecting) { wake(); o.disconnect(); } }, {rootMargin: '0px 0px -18% 0px'}).observe(el);
    }
    new ResizeObserver(() => { if (woken && !isl.running) fit(true); else if (woken) fit(false); }).observe(el);
  }

  // ---------- Mint: one of it on the page, in the hero, in the notch, or on its way somewhere ----------
  const mint = document.createElement('div'), orb = $('[data-slot="hero"] .orb');
  mint.className = 'mint'; mint.dataset.ui = ''; mint.append(orb); document.body.append(mint);
  const R = 108, slots = {hero: $('[data-slot="hero"]'), lip: $('[data-slot="lip"]'), talk: $('[data-slot="talk"]')};
  const hero = $('.hero'), lipEl = $('.lip'), lip = new Island(lipEl, 170);
  const at = {x: 0, y: 0, s: 1, pin: false};
  let flying = false, home = 'hero', lipOut = false, answer = null;
  function place(x, y, s, pin, tilt = 0) {
    Object.assign(at, {x, y, s, pin});
    mint.classList.toggle('pin', pin); mint.classList.toggle('small', s < .3);
    mint.style.transform = `translate(${x.toFixed(1)}px,${y.toFixed(1)}px) rotate(${tilt.toFixed(3)}rad) scale(${s.toFixed(4)})`;
  }
  const centre = el => { const r = el.getBoundingClientRect(); return {x: r.left + r.width / 2, y: r.top + r.height / 2, w: r.width}; };
  // Where Mint rests now. In the hero it scrolls with the page; near the bezel it shrinks and slips into the notch.
  function rest() {
    if (flying) return;
    const h = centre(slots.hero), l = centre(slots[lip.name === 'open' ? 'talk' : 'lip']), big = h.w / (2 * R);
    const from = innerHeight * .42, u = clamp((from - h.y) / (from - l.y), 0, 1);
    home = u >= 1 ? 'lip' : 'hero';
    if (u > .62 && !lipOut) { lipOut = true; lipEl.classList.remove('away'); lip.show(lip.name === 'open' ? 'open' : 'closed'); }        // the big notch has gone up: a small one stays
    else if (u < .5 && lipOut && !answer) { lipOut = false; closeLip(true); lip.go(120, 0, {e: 0, r: 0}); lipEl.classList.add('away'); }
    if (home === 'lip') { const t = centre(slots[lip.name === 'open' ? 'talk' : 'lip']); place(t.x, t.y, t.w / (2 * R), true); }
    else { const e = u * u * (3 - 2 * u); place(h.x + (l.x - h.x) * e, h.y + scrollY, big + (l.w / (2 * R) - big) * e, false); }
  }
  lip.name = 'closed'; lip.centred = true; lipEl.classList.add('away'); lip.go(120, 0, {e: 0, r: 0, snap: true});
  addEventListener('scroll', () => { rest(); clearNumbers(); }, {passive: true});
  addEventListener('resize', () => { if (lipOut) lip.show(lip.name); rest(); });
  document.fonts?.ready.then(rest);
  new ResizeObserver(rest).observe(hero);
  rest();

  // A flight: a curve from here to there, leaning into it.
  function fly(x, y, s, ms = 760) {
    const a = {x: at.x, y: at.pin ? at.y : at.y - scrollY, s: at.s};
    flying = true;
    if (reduce) { place(x, y, s, true); return Promise.resolve(); }
    const d = Math.hypot(x - a.x, y - a.y), c = {x: (a.x + x) / 2 + (y - a.y) * .18, y: Math.min(a.y, y) - Math.min(120, 30 + d * .12)};
    ms = clamp(ms * (.55 + d / 1100), 420, 1150);
    return new Promise(done => {
      const t0 = performance.now(); let px = a.x;
      (function f(n) {
        const t = clamp((n - t0) / ms, 0, 1), u = t < .5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2, v = 1 - u;
        const X = v * v * a.x + 2 * v * u * c.x + u * u * x, Y = v * v * a.y + 2 * v * u * c.y + u * u * y;
        place(X, Y, a.s + (s - a.s) * u, true, clamp((X - px) / 40, -.45, .45)); px = X;
        t < 1 ? requestAnimationFrame(f) : done();
      })(t0);
    });
  }
  async function goHome() {
    const el = heroShown() ? slots.hero : slots[lip.name === 'open' ? 'talk' : 'lip'], c = centre(el);
    await fly(c.x, c.y, c.w / (2 * R));
    flying = false; rest();
  }

  // ---------- its face ----------
  const EMOTES = {smile: 2600, laugh: 2600, love: 3000, blush: 2400, cry: 3000, angry: 2400, surprised: 1600, sleepy: 3400, dizzy: 2600, cool: 3200, wave: 2600, clap: 2600, praise: 2800, dance: 4000};
  function emote(name, o = orb) {
    if (!(name in EMOTES)) return;
    for (const c of [...o.classList]) if (c.startsWith('e-')) o.classList.remove(c);
    void o.offsetWidth; o.classList.add('e-' + name);
    clearTimeout(o._t); o._t = setTimeout(() => o.classList.remove('e-' + name), EMOTES[name]);
  }
  const faces = $$('.orb');
  addEventListener('pointermove', e => {
    for (const o of faces) {
      const r = o.getBoundingClientRect();
      if (r.bottom < -50 || r.top > innerHeight + 50) continue;
      const dx = e.clientX - r.left - r.width / 2, dy = e.clientY - r.top - r.height / 2, d = Math.hypot(dx, dy) || 1, k = Math.min(1, d / 400) * o.offsetWidth * .05;
      for (const eye of $$('.eye', o)) eye.style.transform = `translate(${dx / d * k}px,${dy / d * k}px)`;
    }
  }, {passive: true});
  if (!reduce) setInterval(() => { const o = faces[Math.random() * faces.length | 0]; o.classList.add('blink'); setTimeout(() => o.classList.remove('blink'), 150); }, 1900);
  if (!reduce) { emote('sleepy'); setTimeout(() => emote('surprised'), 900); setTimeout(() => emote('smile'), 2300); }
  let pokes = 0, pokeT;
  orb.addEventListener('click', () => {
    clearTimeout(pokeT); pokeT = setTimeout(() => pokes = 0, 1500);
    orb.classList.remove('poke'); void orb.offsetWidth; orb.classList.add('poke');
    emote(++pokes >= 6 ? 'angry' : pokes >= 3 ? 'dizzy' : ['smile', 'laugh', 'blush'][Math.random() * 3 | 0]);
    if (pokes === 6) say('Hey! That\'s enough.');
  });

  // ---------- speaking: in the hero while it shows, else in the notch ----------
  const replies = $$('[data-reply]'), yesno = $$('[data-yesno]');
  const heroShown = () => scrollY < hero.offsetHeight * .4;
  let foldT;
  function say(text) {
    replies.forEach(r => { r.textContent = text; });
    if (!heroShown()) openLip();
  }
  function openLip(focus) {
    clearTimeout(foldT);
    if (lipOut || flying) {
      lipOut = true;
      lipEl.classList.remove('away');
      if (lip.name !== 'open') { lip.show('open'); rest(); }
      if (focus) $('input', lipEl).focus({preventScroll: true});
    }
    foldT = setTimeout(function fold() { if (lipEl.contains(document.activeElement) || lipEl.matches(':hover') || answer || busy) foldT = setTimeout(fold, 1500); else closeLip(); }, 5200);
  }
  function closeLip(quiet) {
    clearTimeout(foldT);
    if (lip.name === 'open') { const back = lipEl.contains(document.activeElement); lip.show('closed'); if (back) $('[data-open]').focus({preventScroll: true}); if (!quiet) rest(); }
  }
  $('[data-open]').addEventListener('click', () => { replies.forEach(r => r.textContent = 'What should I do?'); openLip(true); });
  document.addEventListener('pointerdown', e => { if (lip.name === 'open' && !lipEl.contains(e.target) && !busy) closeLip(); });

  function ask(question) {                                        // yes or no, where the visitor is
    const here = heroShown(), row = yesno.find(y => !!y.closest('.lip') !== here), from = document.activeElement;
    say(question); row.hidden = false;
    if (!here) { lip.show('open'); clearTimeout(foldT); }
    return new Promise(r => { answer = ok => { answer = null; const back = row.contains(document.activeElement); row.hidden = true; if (back) from?.focus({preventScroll: true}); if (!heroShown()) { lip.show('open'); openLip(); } r(ok); }; $('[data-yes]', row).focus({preventScroll: true}); });
  }
  $$('[data-yes]').forEach(b => b.addEventListener('click', () => answer?.(true)));
  $$('[data-no]').forEach(b => b.addEventListener('click', () => answer?.(false)));

  // ---------- hands: point, outline, click ----------
  let busy = false, run = 0, spot;
  const inBezel = el => !!el.closest('.bezel,.lip');
  async function bring(el, block = 'center') {
    const r = el.getBoundingClientRect(), top = 180;
    if (inBezel(el) || (r.top > top && r.bottom < innerHeight - 40)) return;
    const y = r.height > innerHeight * .7 || block === 'start' ? r.top + scrollY - clamp(innerHeight - r.height - 20, 64, 196) : r.top + scrollY - (innerHeight - r.height) / 2;
    scrollTo({top: Math.max(0, y), behavior: reduce ? 'auto' : 'smooth'});
    for (let last = -1, n = 0; n < 60 && last !== scrollY; n++) { last = scrollY; await wait(90); }
  }
  function outline(el) {
    spot?.remove();
    const r = el.getBoundingClientRect(), pin = inBezel(el), s = spot = document.createElement('div'), p = 7;
    s.className = 'spot' + (pin ? ' pin light' : '') + (el.closest('.hero-notch,.hands .clause,.end,.start-notch,.crew') ? ' light' : '');
    s.style.cssText = `left:${r.left - p}px;top:${r.top - p + (pin ? 0 : scrollY)}px;width:${r.width + 2 * p}px;height:${r.height + 2 * p}px`;
    document.body.append(s); void s.offsetWidth; s.classList.add('on');
    setTimeout(() => { s.classList.remove('on'); setTimeout(() => s.remove(), 260); }, 3200);
  }
  async function pointAt(el, block) {
    const mine = ++run;
    await bring(el, block);
    if (mine !== run) return false;
    const r = el.getBoundingClientRect(), size = 58, side = r.left > 90 ? r.left - 38 : Math.min(innerWidth - 40, r.right + 38);
    outline(el);
    await fly(r.width > innerWidth * .6 ? Math.max(44, r.left + 20) : side, clamp(r.top + Math.min(r.height / 2, 60), 80, innerHeight - 50), size / (2 * R));
    return mine === run;
  }
  async function press(el) {
    if (!await pointAt(el)) return;
    const mine = run, r = el.getBoundingClientRect();         // "stop" and a new request both change `run`
    await fly(clamp(r.left + r.width / 2, 40, innerWidth - 40), r.top + r.height / 2, 40 / (2 * R), 420);
    orb.classList.remove('poke'); void orb.offsetWidth; orb.classList.add('poke');
    await wait(260);
    if (mine !== run) return;
    const link = el.closest('a[href]');
    const here = u => u.host + u.pathname.replace(/index\.html$/, '');      // the name at the top links to this page
    if (link && !link.matches('[data-film]') && here(link) !== here(location)) {
      const out = link.host !== location.host, what = link.matches('[data-download]') ? 'Start the download?' : out ? `Open ${link.host.replace('www.', '')} in a new tab?` : 'Leave this page for the docs?';
      if (!await ask(what)) { if (mine === run) say('Okay, I left it.'); return; }
      if (link.matches('[data-download]')) { link.click(); return; }
      if (out) open(link.href, '_blank', 'noopener'); else location.href = link.href;
      say('Done.');
    } else if (link && !link.hash && !link.matches('[data-film]')) { scrollTo({top: 0, behavior: 'smooth'}); say('That\'s this page. Back to the top.'); }
    else { el.focus({preventScroll: true}); el.click(); say('Clicked.'); }
  }
  let numbers = [];
  function clearNumbers() { if (numbers.length) { numbers.forEach(n => n.tag.remove()); numbers = []; } }
  function showNumbers() {
    clearNumbers();
    const seen = $$('a[href],button,summary,input[type=text]').filter(el => {
      const r = el.getBoundingClientRect();
      if (r.width < 8 || r.height < 8 || r.top < 0 || r.bottom > innerHeight || el.closest('.mint,.lip,.critter,[inert],[hidden]')) return false;
      const top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      return top && (el === top || el.contains(top) || top.contains(el) && top.closest('a,button') === el);
    }).slice(0, 40);
    numbers = seen.map((el, i) => {
      const r = el.getBoundingClientRect(), tag = document.createElement('span');
      tag.className = 'num'; tag.textContent = i + 1; tag.style.cssText = `left:${clamp(r.left - 18, 2, innerWidth - 34)}px;top:${r.top}px;--i:${i}`;
      document.body.append(tag); return {el, tag};
    });
    return numbers.length;
  }

  // ---------- what it understands ----------
  const theme = t => { root.dataset.theme = t; try { localStorage.setItem('mint-theme', t); } catch { /* private window */ } $('[data-switch="dark"]').setAttribute('aria-pressed', String(t === 'dark')); };
  const isDark = () => root.dataset.theme === 'dark';
  const at_ = (sel, text, block) => async () => { say(text); await pointAt($(sel), block); };
  const WORDS = {one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10};
  const KNOWS = [
    [/^(stop|cancel|never ?mind|quiet|shut up)\b/, async () => { run++; answer?.(false); clearNumbers(); window.MintCrew?.stop(); say('Stopped.'); }],
    [/\badd.?ons?\b|^plug.?ins?$|\bmint (peek|windows|switches|apps)\b|^(more )?apps$|^peek$|\bapps can i (add|get|install)|\bmake (my|your) own( add.?on| app)?$|\bmake an? (mint )?app$/, at_('.ad-make h3', 'Add the ones you like. Or make one yourself.')],
    [/(show|put|give).*(numbers?|labels?)\b|^numbers?$/, async () => { closeLip(); const n = showNumbers(); say(`${n} things you can press. Say “click” and a number.`); }],
    [/^(?:(?:click|press|tap|open|choose|number)\s+(?:on\s+)?(?:number\s+)?)?(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)[.!]?$/, async m => {
      if (!numbers.length) { const n = showNumbers(); say(`${n} things have a number now. Which one?`); return; }
      const hit = numbers[(WORDS[m[1]] || +m[1]) - 1];
      if (!hit) { say(`There's no ${m[1]}. The last one is ${numbers.length}.`); return; }
      clearNumbers(); say(`Pressing ${m[1]}.`); await press(hit.el);
    }],
    [/\b(dark|night)\b.*\b(off|out)\b|\b(off|disable|leave|exit|no|not|without)\b.*\b(dark|night)\b/, async () => { if (!isDark()) { say('It\'s already light.'); return; } theme('light'); say('Lights on.'); emote('cool'); }],
    [/\b(lights?|lamp)\b.*\b(off|out)\b|\b(off|out)\b.*\b(lights?|lamp)\b|\b(dark|night)\b(?! shift)/, async () => { if (isDark()) { say('Already dark.'); return; } theme('dark'); say('Lights off. Say “lights on” to undo that.'); emote('sleepy'); }],
    [/\b(lights?|lamp)\b.*\bon\b|\bon\b.*\b(lights?|lamp)\b|\blight mode\b|\bbright/, async () => { theme('light'); say('Lights on.'); emote('cool'); }],
    [/^undo/, async () => { theme(isDark() ? 'light' : 'dark'); say('Undone.'); }],
    [/(where|find|show me|point).*(download|get it|install button)/, at_('.bezel [data-install]', 'Right there, top right.')],
    [/(where|find|show me|point).*(star|github)/, at_('.bezel [data-star]', 'Up there. It would make my day.')],
    [/copy (the |this )?(install |terminal )?(command|line|script)|install (command|line|script)|\bterminal\b|\bcurl\b/, async () => { say('Here. I copied the line for Terminal.'); const b = $('[data-copy]'); if (await pointAt(b)) b.click(); }],
    [/^(please )?((click|press|tap|hit) )?(on )?(the )?(download|get|install)\b/, async () => { say('On it.'); await press($('.bezel [data-install]')); }],
    [/\bstar\b|like you|github|source|code is/, async () => { say('That\'s kind.'); emote('love'); await press($('.bezel [data-star]')); }],
    [/\b(dance|tricks?|perform|sing|fun)\b|(put on|do|give).*show|^show( ?time)?$/, async () => { const mine = ++run; say('Everybody out!'); await bring($('.playground')); await goHome(); if (mine !== run) return; emote('dance'); window.MintCrew?.show(); }],
    [/crew|critters?|astra|luna|sage|cody|background|agents?/, at_('.crew h2', 'Here they are. Poke one.', 'start')],
    [/skydive|freefall|boring|notchnook|alcove|compar|versus|\bvs\b|differen|better than|why (not|you)/, at_('.cmp thead', 'Side by side. I\'m the black column.', 'start')],
    [/free|cost|price|pay|cheap|subscription|money|how much/, at_('.zero', 'Zero. With a free Gemini API key, or models on your own Mac.')],
    [/gemini|api key|\bkey\b|model|claude|chatgpt|ollama|offline|\blocal/, at_('.brains', 'Gemini, or open models on your Mac with no key. Claude and ChatGPT can think along.')],
    [/safe|privacy|private|spy|secure|data|password|delete/, at_('.s.wide', 'This tile says exactly what leaves your Mac.')],
    [/hands|click|type for me|alex|tell .* that|message/, async () => { const mine = ++run; say('Watch the window behind.'); await bring($('.hands'), 'start'); await goHome(); for (let i = 0; i < 4; i++) { if (mine !== run) return; setStage(i); await wait(1700); } if (mine === run) say('That was four steps. Drag me along the track to see them again.'); }],
    [/music|song|play|calendar|my day|shelf|files?|search|switch|notch|mute|disturb/, async t => { const p = /music|song|play/.test(t) ? 'music' : /calendar|day/.test(t) ? 'day' : /shelf/.test(t) ? 'shelf' : /search|file/.test(t) ? 'search' : /switch|mute|disturb/.test(t) ? 'switches' : 'answer'; say('Hanging from the yellow one.'); await bring($('.stage')); await goHome(); showPane(p, true); }],
    [/meeting|notes|recorder/, at_('.t-meet', 'No bot joins your call. It records on your Mac.')],
    [/dictat|type|write|hindi/, at_('.t-dict', 'Hold fn and talk, in any app.')],
    [/google meet|\bcall\b|share.*screen/, at_('.t-call', 'Send /meet, and talk to your Mac from anywhere.')],
    [/phone|telegram|iphone|android/, at_('.t-tele', 'From your phone, through your own Telegram bot.')],
    [/connect|slack|notion|linear|plug|integrat|mcp/, at_('.t-conn', 'These, and anything with an MCP link.')],
    [/convert|merge|shrink|\bzip\b|\bpdf\b/, at_('.t-files', 'Select a file and press Control Option F.')],
    [/clipboard|paste/, at_('.t-clip', 'It keeps what you copied, in order.')],
    [/film|video|movie|trailer|watch/, async () => { say('Under two minutes. Press play.'); await pointAt($('.t-film')); }],
    [/windows|linux|intel|macos|requirement|notari[sz]ed|warning|reliab|question|faq|help/, at_('.qs', 'The honest answers are here.', 'start')],
    [/docs?|manual|guide|how do i/, async () => { say('The docs have it all.'); await press($('.bezel nav a:last-child')); }],
    [/\b(top|start|up again|go up|scroll up)\b/, async t => { /\b(top|start)\b/.test(t) ? scrollTo({top: 0, behavior: 'smooth'}) : scrollBy({top: -innerHeight * .8, behavior: 'smooth'}); say('Going up.'); }],
    [/\b(bottom|end|footer)\b/, async () => { scrollTo({top: document.body.scrollHeight, behavior: 'smooth'}); say('All the way down.'); }],
    [/down|scroll|next|more|keep going|continue/, async () => { scrollBy({top: innerHeight * .8, behavior: 'smooth'}); say('A bit further down.'); }],
    [/what can you|who are you|^help$|commands?/, async () => { say('On this page: find, point, number, click, compare, switch the lights, put on a show.'); emote('wave'); }],
    [/^(hey|hi|hello|yo|namaste|good (morning|evening))\b/, async () => { say('Hey! Ask me to find something on this page.'); emote('wave'); }],
    [/thank|love|cute|nice|cool|good/, async () => { say('Aw. Thank you.'); emote('blush'); }],
    [/bad|ugly|hate|stupid/, async () => { say('Ouch.'); emote('cry'); }],
  ];
  const ANYTIME = /^(stop|cancel)/;
  async function understand(raw) {
    const text = raw.toLowerCase().replace(/^\s*(hey|ok|okay)?[\s,]*mint(?! (?:peek|windows|switches|apps)\b)[\s,!.]*/, '').replace(/[?!.]+$/, '').trim();
    if (!text) { say('Hey! Ask me to find something on this page.'); emote('wave'); return; }
    if (answer && /^(yes|yeah|yep|yup|sure|ok|okay|go|go ahead|do it|please do|yes please)$/.test(text)) { answer(true); return; }
    if (answer && /^(no|nope|nah|not yet|no thanks|don'?t)$/.test(text)) { answer(false); return; }
    if (busy) { run++; if (!ANYTIME.test(text)) await wait(120); }
    answer?.(false);
    busy = true; orb.classList.add('think');
    await wait(220); orb.classList.remove('think');
    try {
      for (const [rx, act] of KNOWS) { const m = text.match(rx); if (m) { const byNumber = rx.source.startsWith('^(?:(?:click'); if (!byNumber) clearNumbers(); await act(byNumber ? m : text); return; } }
      say('I only know tricks for this page. The Mint on your Mac can take that one.'); emote('blush');
    } finally {
      busy = false;
      const mine = run;
      setTimeout(() => { if (flying && !busy && mine === run) goHome(); }, 1500);
    }
  }
  $$('[data-ask]').forEach(f => f.addEventListener('submit', e => {
    e.preventDefault(); const i = $('input', f), t = i.value; i.value = ''; if (t.trim()) understand(t);
  }));
  $$('[data-say]').forEach(b => b.addEventListener('click', async () => {
    const i = $('#ask-hero'), t = b.dataset.say;
    if (!reduce) for (let n = 1; n <= t.length; n++) { i.value = t.slice(0, n); await wait(16); }
    await wait(200); i.value = ''; understand(t);
  }));
  $$('[data-hang]').forEach(b => b.addEventListener('click', () => understand(b.dataset.hang)));
  { const d = new Date(); $('[data-wd]').textContent = d.toLocaleDateString('en', {weekday: 'short'}); $('[data-dn]').textContent = d.getDate(); }
  let esc = 0;
  addEventListener('keydown', e => { if (e.key !== 'Escape') return; const n = Date.now(); if (answer) answer(false); else if (n - esc < 600) { understand('stop'); } else { clearNumbers(); closeLip(); } esc = n; });

  // ---------- the notch that does things ----------
  const stage = $('.stage'), show = new Island($('[data-island="show"]'), 150);
  const PHRASES = {music: 'play some lo-fi', day: 'what\'s on today?', shelf: 'hold on to these', search: 'find the launch plan', switches: 'turn on dark mode', code: 'what\'s Claude doing?', answer: 'what needs me?'};
  const FACTS = {music: 'Spotify or Apple Music, any song, artist or mood.', day: 'Your real calendar and reminders, and a heads-up before a meeting.',
    shelf: 'Drop anything on the notch and carry it to another app, or AirDrop it.', search: 'Apps, files and folders on your Mac, or press Ask Mint.',
    switches: 'Dark mode is live: press it and this page goes dark. In the app they all are.', code: 'Claude Code and Codex, step by step. Allow or deny without changing window.',
    answer: 'Ask out loud. Long answers come as a card you can read.'};
  let auto = true;
  function showPane(name, byHand) {
    if (byHand) auto = false;
    show.show(name);
    $$('[data-pane]').forEach(b => { const on = b.dataset.pane === name; b.setAttribute('aria-selected', String(on)); b.tabIndex = on ? 0 : -1; });
    const phrase = $('[data-phrase]');
    if (phrase.textContent !== `“${PHRASES[name]}”`) { phrase.textContent = `“${PHRASES[name]}”`; if (!reduce) phrase.animate([{opacity: 0, transform: 'translateY(28px)'}, {opacity: 1, transform: 'none'}], {duration: 520, easing: 'cubic-bezier(.22,1,.36,1)'}); }
    $('[data-fact]').textContent = FACTS[name];
  }
  const tabs = $$('[data-pane]'), names = $('.names');
  // The stage is as tall as its tallest pane and the words under it.
  function tall() {
    const box = $('.fact'), words = [$('[data-phrase]'), $('[data-fact]')], was = words.map(w => w.textContent); let need = 0;
    for (const p of $$('.show-island > .pane')) { words[0].textContent = `“${PHRASES[p.dataset.name]}”`; words[1].textContent = FACTS[p.dataset.name]; need = Math.max(need, p.offsetHeight + box.offsetHeight + parseFloat(getComputedStyle(box).bottom) + 34); }
    words.forEach((w, i) => { w.textContent = was[i]; }); stage.style.setProperty('--tall', Math.ceil(need) + 'px');
  }
  tabs.forEach((b, i) => {
    b.addEventListener('click', () => { showPane(b.dataset.pane, true); if (innerWidth < 861) b.scrollIntoView({behavior: 'smooth', inline: 'center', block: 'nearest'}); });
    b.addEventListener('keydown', e => { const d = {ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1}[e.key]; if (!d) return; e.preventDefault(); const n = tabs[(i + d + tabs.length) % tabs.length]; showPane(n.dataset.pane, true); n.focus(); });
  });
  stage.addEventListener('pointerdown', () => { auto = false; });
  stage.addEventListener('focusin', () => { auto = false; });
  let stageSeen = false;
  new IntersectionObserver(e => { stageSeen = e[0].isIntersecting; }, {threshold: .5}).observe(stage);
  showPane('music');
  tall();
  document.fonts?.ready.then(() => { tall(); show.show(show.name); });
  addEventListener('resize', () => { tall(); show.show(show.name); });
  if (!reduce) setInterval(() => { if (auto && stageSeen && !document.hidden && !names.matches(':hover,:focus-within')) showPane(tabs[(tabs.findIndex(b => b.dataset.pane === show.name) + 1) % tabs.length].dataset.pane); }, 4200);

  const playBtn = $('.u-play'); let sec = 48;
  playBtn.addEventListener('click', () => playBtn.setAttribute('aria-pressed', String(playBtn.getAttribute('aria-pressed') !== 'true')));
  setInterval(() => {
    if (playBtn.getAttribute('aria-pressed') !== 'true' || !stageSeen) return;
    sec = (sec + 1) % 194; $('[data-t]').textContent = `${sec / 60 | 0}:${String(sec % 60).padStart(2, '0')}`; $('.u-bar i').style.transform = `scaleX(${sec / 194})`;
  }, 1000);
  const today = new Date(), monday = new Date(today); monday.setDate(today.getDate() - (today.getDay() + 6) % 7);
  $('[data-week]').innerHTML = [...'MTWTFSS'].map((l, i) => { const d = new Date(monday); d.setDate(monday.getDate() + i); return `<span${d.toDateString() === today.toDateString() ? ' class="now"' : ''}>${l}<b>${d.getDate()}</b></span>`; }).join('');
  const FILES = [['Launch plan.pdf', 'PDF'], ['Launch photos', 'Folder'], ['Launchpad', 'App'], ['Sunset.jpg', 'Picture'], ['Lease 2026.pdf', 'PDF'], ['Invoice 204.pdf', 'PDF'], ['Interview notes.txt', 'Text'], ['Brand assets', 'Folder'], ['Budget.xlsx', 'Spreadsheet'], ['Safari', 'App']];
  const find = $('#find-files'), results = $('[data-results]');
  const search = () => { const q = find.value.trim().toLowerCase(), hits = FILES.filter(f => f[0].toLowerCase().includes(q)).slice(0, 4); results.replaceChildren(...(hits.length ? hits : [['Ask Mint about “' + find.value + '”', 'Return']]).map(([a, b]) => { const li = document.createElement('li'), s = document.createElement('span'); li.textContent = a; s.textContent = b; li.append(s); return li; })); };
  find.addEventListener('input', search); search();
  $$('[data-switch]').forEach(b => b.addEventListener('click', () => {
    if (b.dataset.switch === 'dark') { theme(isDark() ? 'light' : 'dark'); return; }
    b.setAttribute('aria-pressed', String(b.getAttribute('aria-pressed') !== 'true'));
  }));
  $('[data-switch="dark"]').setAttribute('aria-pressed', String(isDark()));
  $$('[data-files] .f').forEach(f => f.addEventListener('click', () => { const g = f.classList.toggle('gone'); $('[data-shelf-note]').textContent = g ? `${f.textContent} is on its way by AirDrop.` : 'Back on the shelf.'; }));
  const codeAsk = $('[data-code-ask]').innerHTML;
  $('[data-code-ask]').addEventListener('click', async e => {
    const b = e.target.closest('[data-code]'); if (!b) return;
    const box = $('[data-code-ask]'), now = $('[data-code-now]'), yes = b.dataset.code === 'yes', back = box.contains(document.activeElement);
    box.innerHTML = yes ? '<code>$ npm test</code>' : '<code>Denied. It will try another way.</code>'; now.textContent = yes ? 'Running the tests' : 'Waiting for you';
    if (back) { box.tabIndex = -1; box.focus({preventScroll: true}); }
    if (yes) { await wait(900); box.innerHTML = '<code>$ npm test\n48 passed\n0 failed</code>'; now.textContent = 'Tests passed'; now.className = 'done'; }
    await wait(5000); box.innerHTML = codeAsk; if (document.activeElement === box) $('[data-code]', box).focus({preventScroll: true}); now.textContent = 'Wants to run the tests'; now.className = 'now';
  });

  // ---------- hands: four steps on one track ----------
  const desk = $('.desk'), range = $('.track input'), clauses = $$('.clauses span'), STEPS = ['Hears', 'Finds', 'Asks', 'Checks'];
  const NOTES = ['“Hey Mint, answer Alex, Friday is fine.” Talk, or press Command J and type.', 'It reads the app like a screen reader does, in its own window. Your mouse and keyboard stay yours.',
    'You didn\'t give it the exact words, so it shows you first. No answer means no.', 'It looks again before it says done. If it didn\'t work, it tells you that instead.'];
  const heads = $$('.win header b');
  function setStage(i) {
    i = clamp(+i, 0, 3); desk.dataset.stage = i; range.value = i; range.setAttribute('aria-valuetext', STEPS[i]);
    $('.track').style.setProperty('--p', i / 3);
    clauses.forEach((c, n) => { c.classList.toggle('on', n === i); });
    $$('.track li').forEach((l, n) => l.classList.toggle('on', n === i));
    $('[data-stage-note]').textContent = NOTES[i];
    const o = $('.thumb'); ['listen', 'think', 'happy'].forEach(c => o.classList.remove(c)); o.classList.add(['listen', 'think', 'think', 'happy'][i]);
  }
  range.addEventListener('input', () => setStage(range.value));
  $$('[data-step]').forEach(b => b.addEventListener('click', () => setStage(b.dataset.step)));
  $$('[data-send]').forEach(b => b.addEventListener('click', () => { const n = b.dataset.send === 'yes' ? 3 : 1; setStage(n); $(`[data-step="${n}"]`).focus({preventScroll: true}); }));
  setStage(0);

  const guard = $('[data-guard]'), guardText = guard.innerHTML;
  guard.addEventListener('click', async e => {
    const b = e.target.closest('[data-ok]'); if (!b) return;
    const files = $$('li', guard), yes = b.dataset.ok === 'yes';
    $$('[data-ok]', guard).forEach(x => { x.disabled = true; });          // the first press is the answer
    if (yes) { files.forEach((f, i) => { f.style.transitionDelay = i * 70 + 'ms'; f.classList.add('gone'); }); await wait(520); }
    $('strong', guard).textContent = yes ? 'In the Trash. “Undo that” brings them back.' : 'Left alone. Nothing was touched.';
    b.parentElement.innerHTML = `<button type="button" data-again>${yes ? 'Undo that' : 'Ask me again'}</button>`;
    const again = $('[data-again]', guard); again.focus({preventScroll: true}); again.addEventListener('click', () => { guard.innerHTML = guardText; $('[data-ok]', guard).focus({preventScroll: true}); }, {once: true});
  });

  // ---------- comparison on a phone: one rival at a time ----------
  $$('.pick button').forEach(b => b.addEventListener('click', () => { $('.cmp table').dataset.col = b.dataset.col; $$('.pick button').forEach(x => x.setAttribute('aria-pressed', String(x === b))); }));

  // ---------- the welcome window ----------
  const who = $('#name'), hi = $('[data-hi]'), wOrb = $('.welcome .orb');
  who.addEventListener('input', () => { const n = who.value.trim(); hi.textContent = n ? `Nice to meet you, ${n}!` : 'Hi! What should I call you?'; if (n.length === 1 || !n) emote(n ? 'smile' : 'surprised', wOrb); });
  who.addEventListener('focus', () => { if (who.value === 'Alex') who.select(); });
  $$('.welcome [type=radio]').forEach(r => r.addEventListener('change', () => { hi.textContent = r.value === 'notch' ? 'The notch it is.' : 'A corner. Cosy.'; emote('love', wOrb); }));
  $('.welcome').addEventListener('submit', e => e.preventDefault());

  // ---------- download, copy, film ----------
  // (install.js has the Install buttons, and finds the disk image)
  const links = $$('[data-download]'), onMac = /Mac/.test(navigator.platform) && navigator.maxTouchPoints < 2;
  if (!onMac) $$('.hero-get .btn').forEach(a => { a.textContent = 'Send this to my Mac'; a.dataset.share = ''; });
  links.forEach(a => {
    a.addEventListener('click', async e => {
      if ('share' in a.dataset) {
        e.preventDefault();
        if (navigator.share) navigator.share({title: 'Hey Mint', url: 'https://hey-mint.pages.dev/'}).catch(() => {});
        else { await navigator.clipboard?.writeText('https://hey-mint.pages.dev/').catch(() => {}); a.textContent = 'Link copied'; }
        return;
      }
      if (onMac && a.href.endsWith('.dmg')) say('Downloading. Then drag me into Applications and say hey.');
    });
  });
  document.querySelectorAll('[data-copy]').forEach(b => b.addEventListener('click', async () => {
    const line = $('code', b.parentElement);
    try { await navigator.clipboard.writeText(line.textContent); b.textContent = 'Copied'; } catch { getSelection().selectAllChildren(line); b.textContent = 'Selected'; }
    setTimeout(() => { b.textContent = 'Copy'; }, 2400);
  }));
  const cinema = $('[data-cinema]'), movie = $('video', cinema);
  $('[data-film]').addEventListener('click', e => { if (e.metaKey || e.ctrlKey || e.shiftKey) return; e.preventDefault(); cinema.showModal(); movie.play().catch(() => {}); });
  $('[data-close]').addEventListener('click', () => cinema.close());
  cinema.addEventListener('click', e => { if (e.target === cinema) cinema.close(); });
  cinema.addEventListener('close', () => movie.pause());

  // ---------- arriving, and scenes that run only while you can see them ----------
  const groups = new Map();
  $$('[data-in]').forEach(el => { const g = el.parentElement, n = groups.get(g) || 0; el.style.setProperty('--d', Math.min(n, 5)); groups.set(g, n + 1); });
  const io = new IntersectionObserver(es => es.forEach(e => { if (!e.isIntersecting) return; io.unobserve(e.target); e.target.classList.add('in'); setTimeout(() => e.target.classList.add('done'), 1500); }), {rootMargin: '0px 0px -8% 0px', threshold: .06});
  $$('[data-in],.figure,.mark').forEach(el => io.observe(el));
  // The scenes on the board: steps 0 to n, over and over while you can see them.
  $$('[data-scene]').forEach(t => {
    if (reduce) return;
    const last = +t.dataset.scene, parts = $$('[data-s]', t), lit = $$('[data-lit]', t); let timer, k = 0;
    const set = n => {
      k = n; t.dataset.at = n;
      parts.forEach(e => e.classList.toggle('sc-on', n >= +e.dataset.s && n <= +(e.dataset.until ?? 99)));
      lit.forEach(e => e.classList.toggle('sc-lit', e.dataset.lit.split(' ').includes(String(n))));
    };
    const next = () => { timer = setTimeout(() => { set(k === last ? 0 : k + 1); next(); }, k === last ? 3600 : last > 6 ? 420 : 1350); };
    t.classList.add('live'); set(last);
    new IntersectionObserver(e => { clearTimeout(timer); t.classList.toggle('run', e[0].isIntersecting); if (e[0].isIntersecting) { set(0); next(); } }, {threshold: .35}).observe(t);
  });
  if (!reduce) $$('.ticker .row').forEach(r => { const c = r.firstElementChild.cloneNode(true); c.setAttribute('aria-hidden', 'true'); r.append(c, ...[c.cloneNode(true), c.cloneNode(true)]); });
  new IntersectionObserver(e => $$('.ticker .row').forEach(r => r.classList.toggle('go', e[0].isIntersecting))).observe($('.ticker'));

  // The critters (critters.js) ask Mint to make a face or say something.
  window.PageMint = {emote, say: () => {}};                     // it only speaks when spoken to
})();
