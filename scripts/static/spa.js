// Router SPA: tukar konten halaman tanpa reload. Timer/listener/observer/fetch tiap halaman dilacak lalu
// dihentikan saat pindah halaman, dan skrip halaman baru dijalankan di scope sendiri (tidak bentrok const/let).
(() => {
  if (window.__spa) return;
  window.__spa = 1;
  const W = window, D = document;
  const oAdd = EventTarget.prototype.addEventListener, oRm = EventTarget.prototype.removeEventListener;
  const oST = W.setTimeout.bind(W), oSI = W.setInterval.bind(W), oCT = W.clearTimeout.bind(W), oCI = W.clearInterval.bind(W);
  const oRAF = W.requestAnimationFrame.bind(W), oCAF = W.cancelAnimationFrame.bind(W), oFetch = W.fetch.bind(W);
  const PAGE = /^\/(ihsg|watchlist|stock-explorer|explorer|mmd-explorer|konglo|own|portfolio|docs|chart\/[^/]+|mmd\/[^/]+)?\/?$/;
  const fresh = () => ({t: new Set(), i: new Set(), r: new Set(), l: [], o: []});
  let gen = 0, res = fresh(), nav = 0, at = location.pathname + location.search;

  W.setTimeout = (f, ms, ...a) => {
    if (typeof f !== 'function') return oST(f, ms);
    const s = res, id = oST(() => { s.t.delete(id); f(...a); }, ms);
    s.t.add(id);
    return id;
  };
  W.clearTimeout = id => { res.t.delete(id); oCT(id); };
  W.setInterval = (f, ms, ...a) => { const id = oSI(f, ms, ...a); res.i.add(id); return id; };
  W.clearInterval = id => { res.i.delete(id); oCI(id); };
  W.requestAnimationFrame = f => { const s = res, id = oRAF(ts => { s.r.delete(id); f(ts); }); s.r.add(id); return id; };
  W.cancelAnimationFrame = id => { res.r.delete(id); oCAF(id); };
  for (const T of [W, D]) T.addEventListener = (t, f, o) => { res.l.push([T, t, f, o]); oAdd.call(T, t, f, o); };
  for (const k of ['MutationObserver', 'ResizeObserver', 'IntersectionObserver']) {
    const O = W[k];
    if (O) W[k] = class extends O { constructor(cb, o) { super(cb, o); res.o.push(this); } };
  }
  // Fetch milik halaman lama yang selesai sesudah pindah halaman tidak pernah di-resolve, jadi kodenya berhenti di situ.
  W.fetch = (...a) => {
    const g = gen, hold = p => new Promise((ok, no) => p.then(v => g === gen && ok(v), e => g === gen && no(e)));
    return hold(oFetch(...a).then(r => {
      for (const m of ['json', 'text', 'blob', 'arrayBuffer']) { const f = r[m].bind(r); r[m] = () => hold(f()); }
      return r;
    }));
  };
  const oPush = history.pushState.bind(history), oRep = history.replaceState.bind(history);
  const depth = () => (history.state && history.state.ff) || 0;
  history.replaceState = (state, title, url) => {
    const cur = (history.state && typeof history.state === 'object') ? history.state : {};
    const s = Object.assign({}, cur, state || {});
    if (s.ff == null) s.ff = 0;
    oRep(s, title, url);
    at = location.pathname + location.search;
  };
  history.pushState = (state, title, url) => {
    oPush(Object.assign({}, state || {}, {ff: depth() + 1}), title, url);
    at = location.pathname + location.search;
  };
  if (!history.state || history.state.ff == null) oRep({ff: 0}, '', location.href);

  function leave() {
    const s = res;
    gen++;
    res = fresh();
    s.t.forEach(oCT); s.i.forEach(oCI); s.r.forEach(oCAF);
    s.l.forEach(([T, t, f, o]) => oRm.call(T, t, f, o));
    s.o.forEach(o => o.disconnect());
  }

  const bar = D.createElement('div'), off = D.createElement('div');
  bar.id = 'spaBar';
  off.id = 'pwaOff';
  off.title = 'Tidak ada koneksi: data yang tampil adalah salinan terakhir yang tersimpan di perangkat';
  off.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h.01"/><path d="M8.5 16.43a5 5 0 0 1 7 0"/><path d="M5 12.86a10 10 0 0 1 5.17-2.69"/><path d="M19 12.86a10 10 0 0 0-2-1.46"/><path d="M2 8.82a15 15 0 0 1 4.18-2.65"/><path d="M22 8.82a15 15 0 0 0-11.29-3.76"/><path d="m2 2 20 20"/></svg>Offline · data cache';
  const online = () => { off.style.display = navigator.onLine ? 'none' : 'flex'; };
  const inAppNav = () => W.matchMedia('(display-mode: standalone), (display-mode: fullscreen), (max-width: 760px)').matches;
  const backBtn = D.createElement('button');
  backBtn.id = 'spaBack';
  backBtn.className = 'ri';
  backBtn.type = 'button';
  backBtn.title = 'Kembali';
  backBtn.setAttribute('aria-label', 'Kembali');
  backBtn.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M19 12H5"/><path d="m12 19-7-7 7-7"/></svg>';
  backBtn.onclick = () => { if (depth() > 0) history.back(); else go('/'); };
  const placeBack = () => {
    const mobile = W.matchMedia('(max-width: 760px)').matches;
    if (mobile) {
      const host = D.querySelector('.top, #lhd, header');
      if (host) { host.insertBefore(backBtn, host.firstChild); return; }
      const h1 = D.querySelector('main > h1');
      if (h1) {
        const row = D.createElement('div');
        row.style.cssText = 'display:flex;align-items:center;gap:8px';
        h1.before(row);
        row.append(backBtn, h1);
        return;
      }
    }
    const rail = D.querySelector('.rail');
    const logo = rail && rail.querySelector('.logo');
    if (logo) logo.after(backBtn);
    else if (rail) rail.insertBefore(backBtn, rail.firstChild);
    else D.body.append(backBtn);
  };
  const syncBack = () => { backBtn.hidden = !(inAppNav() && depth() > 0); };
  const mount = () => { placeBack(); syncBack(); D.body.append(bar, off); online(); };
  let barT;
  const progress = p => {
    oCT(barT);
    bar.style.opacity = p < 100 ? '1' : '0';
    bar.style.width = p + '%';
    if (p >= 100) barT = oST(() => { bar.style.width = '0'; }, 300);
  };
  const load = src => [...D.scripts].some(s => s.src === src) ? Promise.resolve() : new Promise(ok => {
    const e = D.createElement('script');
    e.src = src;
    e.onload = e.onerror = ok;
    D.head.appendChild(e);
  });
  const full = href => { location.href = href; };
  const CSS = 'style:not([data-shell]),link[rel=stylesheet]:not([data-shell])';

  async function go(href, push = true) {
    const u = new URL(href, location.href);
    if (u.origin !== location.origin || location.protocol === 'file:' || !PAGE.test(u.pathname)) return full(u.href);
    const id = ++nav;
    progress(30);
    let r, html;
    try {
      r = await oFetch(u.href, {headers: {Accept: 'text/html'}, credentials: 'same-origin'});
      html = await r.text();
    } catch (_) { return full(u.href); }
    if (id !== nav) return;
    if (!r.ok || new URL(r.url).pathname === '/login' || !(r.headers.get('content-type') || '').includes('text/html')) return full(u.href);
    const doc = new DOMParser().parseFromString(html, 'text/html');
    if (!doc.querySelector('.rail')) return full(u.href);
    progress(70);
    for (const s of doc.head.querySelectorAll('script[src]:not([data-shell])')) await load(s.src);
    if (id !== nav) return;
    leave();
    if (push) history.pushState(null, '', u.href);
    at = location.pathname + location.search;
    D.title = doc.title;
    D.head.querySelectorAll(CSS).forEach(e => e.remove());
    doc.head.querySelectorAll(CSS).forEach(e => D.head.appendChild(D.importNode(e, true)));
    const scripts = [...doc.body.querySelectorAll('script')].map(s => { s.remove(); return s; });
    D.body.replaceWith(D.importNode(doc.body, true));
    mount();
    W.scrollTo(0, 0);
    for (const s of scripts) {
      if (s.src) { await load(s.src); continue; }
      const e = D.createElement('script');
      e.textContent = `(()=>{\n${s.textContent}\n})()`;
      D.body.appendChild(e);
      e.remove();
    }
    if (u.hash) D.getElementById(decodeURIComponent(u.hash.slice(1)))?.scrollIntoView();
    placeBack();
    syncBack();
    progress(100);
  }
  W.spaGo = href => go(href);
  // Di PWA terpasang / HP, tab baru = layar/aplikasi baru; link internal target=_blank dibuka di layar yang sama.
  const inApp = W.matchMedia('(display-mode: standalone), (display-mode: fullscreen), (max-width: 760px), (pointer: coarse)');

  oAdd.call(W, 'click', e => {
    if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const a = e.target.closest && e.target.closest('a[href]');
    if (!a || a.hasAttribute('download')) return;
    if (a.target && a.target !== '_self' && !(a.target === '_blank' && (inApp.matches || navigator.standalone))) return;
    const u = new URL(a.href, location.href);
    if (u.origin !== location.origin || !PAGE.test(u.pathname)) return;
    if (u.pathname + u.search === location.pathname + location.search && u.hash) return;
    e.preventDefault();
    go(u.href);
  });
  oAdd.call(W, 'popstate', () => { if (location.pathname + location.search !== at) go(location.href, false); });
  oAdd.call(W, 'online', online);
  oAdd.call(W, 'offline', online);
  oAdd.call(D, 'DOMContentLoaded', mount);
  if ('serviceWorker' in navigator) oAdd.call(W, 'load', () => navigator.serviceWorker.register('/sw.js').catch(() => 0));
})();
