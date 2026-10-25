// Command palette (Ctrl+K / "/"): ketik ticker + fungsi ala command line terminal, Enter untuk membuka.
// Dimuat sebelum spa.js dan memakai addEventListener/fetch asli agar tidak ikut dibersihkan saat pindah halaman.
(() => {
  if (window.__pal) return;
  window.__pal = 1;
  const D = document, on = EventTarget.prototype.addEventListener, F = window.fetch.bind(window);
  const PAGES = [
    ['IHSG', '/', 'IHSG Flow — kondisi pasar'],
    ['WL', '/watchlist', 'Watchlist — rencana & eksekusi'],
    ['EXP', '/stock-explorer', 'Stock Explorer — screener foreign flow'],
    ['MMDX', '/mmd-explorer', 'Explorer Bandarmologi'],
    ['KONGLO', '/konglo', 'Konglo Screener'],
    ['OWN', '/own', 'BEI 1 Persen — kepemilikan'],
    ['PF', '/portfolio', 'Portofolio — analisis investor'],
    ['DOCS', '/docs', 'Dokumentasi'],
  ];
  const FN = [
    ['CH', s => '/chart/' + s, 'Foreign Flow Chart'],
    ['MMD', s => '/mmd/' + s, 'MM Detector Pro'],
    ['OWN', s => '/own#/stock/' + s, 'Kepemilikan KSEI'],
  ];
  const ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/></svg>';
  const CSS = `#pal{position:fixed;inset:0;z-index:10002;display:none;align-items:flex-start;justify-content:center;padding-top:12vh;background:#0008}
#pal.on{display:flex}
#pal .bx{width:min(560px,92vw);background:var(--panel,#14161c);border:1px solid var(--line,#252a33);border-radius:10px;box-shadow:0 12px 40px #0009;overflow:hidden;color:var(--txt,#d6dae1);font:13px/1.4 system-ui,Segoe UI,sans-serif}
#pal .in{display:flex;align-items:center;gap:8px;padding:10px 12px;border-bottom:1px solid var(--line,#252a33)}
#pal .in svg{width:17px;height:17px;color:var(--mut,#8a93a3);flex-shrink:0}
#pal input{flex:1;background:none;border:0;outline:0;color:inherit;font:600 15px Consolas,monospace;text-transform:uppercase;padding:2px 0}
#pal input::placeholder{text-transform:none;font:13px system-ui,Segoe UI,sans-serif;color:var(--mut,#8a93a3)}
#pal ul{list-style:none;margin:0;padding:4px;max-height:50vh;overflow-y:auto}
#pal li{display:flex;align-items:center;gap:10px;padding:7px 10px;border-radius:6px;cursor:pointer}
#pal li.on{background:var(--blue,#2563eb);color:#fff}
#pal li b{font:700 12px Consolas,monospace;min-width:92px;letter-spacing:.04em}
#pal li span{color:var(--mut,#8a93a3)}#pal li.on span,#pal li.on small{color:#fffc}
#pal li small{margin-left:auto;font:10px Consolas,monospace;letter-spacing:.06em;text-transform:uppercase;color:var(--mut,#8a93a3)}
#pal .no{padding:14px;color:var(--mut,#8a93a3);text-align:center}
#pal .ft{display:flex;gap:14px;padding:7px 12px;border-top:1px solid var(--line,#252a33);color:var(--mut,#8a93a3);font-size:11px}
#pal kbd{font:10px Consolas,monospace;border:1px solid var(--line,#252a33);border-radius:3px;padding:0 4px;margin-right:2px}`;

  let tk = null, set = new Set(), el, inp, ul, items = [], sel = 0;
  const recent = () => { try { return JSON.parse(localStorage.palRecent || '[]'); } catch (_) { return []; } };
  const remember = s => { localStorage.palRecent = JSON.stringify([s, ...recent().filter(x => x !== s)].slice(0, 6)); };
  const load = () => tk || (tk = F('/tickers', {credentials: 'same-origin'})
    .then(r => r.ok ? r.json() : []).catch(() => []).then(a => { set = new Set(a); }));
  const isT = s => set.size ? set.has(s) : /^[A-Z]{4}$/.test(s);

  function compute(q) {
    const w = q.trim().toUpperCase().split(/\s+/).filter(Boolean);
    const t = w.find(isT), f = w.find(x => x !== t && FN.some(([c]) => c.startsWith(x)));
    if (t) {
      const fs = f ? [...FN.filter(([c]) => c.startsWith(f)), ...FN.filter(([c]) => !c.startsWith(f))] : FN;
      return fs.map(([c, u, l]) => ({k: `${t} ${c}`, u: u(t), l, g: 'Saham', s: t}));
    }
    const p = w[0] || '';
    const ts = (p ? [...set].filter(s => s.startsWith(p)).slice(0, 8) : recent())
      .map(s => ({k: `${s} CH`, u: '/chart/' + s, l: 'Foreign Flow Chart', g: p ? 'Saham' : 'Terakhir', s}));
    const pg = PAGES.filter(([c, , l]) => !p || c.startsWith(p) || l.toUpperCase().includes(p))
      .map(([c, u, l]) => ({k: c, u, l, g: 'Halaman'}));
    return [...ts, ...pg];
  }

  function render() {
    items = compute(inp.value);
    sel = Math.min(sel, Math.max(items.length - 1, 0));
    ul.innerHTML = items.length
      ? items.map((it, i) => `<li data-i="${i}" class="${i === sel ? 'on' : ''}"><b>${it.k}</b><span>${it.l}</span><small>${it.g}</small></li>`).join('')
      : '<div class="no">Tidak ada hasil. Contoh: <b>BBRI</b>, <b>BBRI MMD</b>, <b>KONGLO</b></div>';
    ul.querySelector('.on')?.scrollIntoView({block: 'nearest'});
  }

  function go(it) {
    if (!it) return;
    close();
    if (it.s) remember(it.s);
    const u = new URL(it.u, location.href);
    if (u.pathname === location.pathname && u.hash) { location.hash = u.hash; return; }
    window.spaGo ? window.spaGo(u.pathname + u.search + u.hash) : (location.href = u.href);
  }

  function build() {
    const st = D.createElement('style');
    st.dataset.shell = '';
    st.textContent = CSS;
    D.head.appendChild(st);
    el = D.createElement('div');
    el.id = 'pal';
    el.innerHTML = `<div class="bx" role="dialog" aria-label="Command palette"><div class="in">${ICON}<input placeholder="Ticker + fungsi, mis. BBRI MMD — atau nama halaman" spellcheck="false" autocomplete="off"></div><ul></ul>
<div class="ft"><span><kbd>↑</kbd><kbd>↓</kbd>pilih</span><span><kbd>Enter</kbd>buka</span><span><kbd>Esc</kbd>tutup</span><span style="margin-left:auto">Fungsi: CH · MMD · OWN</span></div></div>`;
    inp = el.querySelector('input');
    ul = el.querySelector('ul');
    inp.addEventListener('input', () => { sel = 0; render(); });
    inp.addEventListener('keydown', e => {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (items.length) sel = (sel + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
        render();
      } else if (e.key === 'Enter') { e.preventDefault(); go(items[sel]); }
      else if (e.key === 'Escape') { e.preventDefault(); close(); }
    });
    el.addEventListener('mousedown', e => { if (e.target === el) close(); });
    ul.addEventListener('click', e => { const li = e.target.closest('li'); if (li) go(items[+li.dataset.i]); });
  }

  function open() {
    if (!el) build();
    if (!el.isConnected) D.body.appendChild(el);
    el.classList.add('on');
    inp.value = '';
    sel = 0;
    render();
    inp.focus();
    load().then(() => { if (el.classList.contains('on')) render(); });
  }
  function close() { el?.classList.remove('on'); }

  on.call(D, 'keydown', e => {
    const k = (e.key || '').toLowerCase(), t = e.target;
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName || '') || t.isContentEditable;
    if ((k === 'k' && (e.ctrlKey || e.metaKey) && !e.altKey) || (k === '/' && !typing && !e.ctrlKey && !e.metaKey && !e.altKey)) {
      e.preventDefault();
      el?.classList.contains('on') ? close() : open();
    }
  });
})();
