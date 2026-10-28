const VER = 'ffpro-v15';
const PAGES = ['/', '/watchlist', '/stock-explorer', '/mmd-explorer', '/konglo', '/own', '/docs'];
const STATIC = ['/manifest.webmanifest', '/icon-192.png', '/icon-512.png', '/apple-touch-icon.png', '/spa.js', '/palette.js'];
const NO_CACHE = /^\/(login|logout|healthz|sw\.js|queue|status\/|ownapi\/reload|mmdx|portfolio|pfapi|fundaapi|cicil)/;
const SLOW_MS = 6000;

const OFFLINE = `<!doctype html><html lang="id"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Offline · FF Pro</title><style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0b0c10;color:#d6dae1;font:14px/1.5 system-ui,Segoe UI,sans-serif}
.card{background:#14161c;border:1px solid #252a33;border-radius:10px;padding:28px 32px;max-width:420px;text-align:center}h1{font-size:16px;letter-spacing:.06em;margin:12px 0 6px}
p{color:#8a93a3;margin:0 0 16px}button{background:#2563eb;color:#fff;border:0;border-radius:6px;padding:8px 16px;cursor:pointer;font:inherit}svg{width:36px;height:36px;color:#f97316}</style></head>
<body><div class="card"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h.01"/><path d="M8.5 16.43a5 5 0 0 1 7 0"/><path d="M5 12.86a10 10 0 0 1 5.17-2.69"/><path d="M19 12.86a10 10 0 0 0-2-1.46"/><path d="M2 8.82a15 15 0 0 1 4.18-2.65"/><path d="M22 8.82a15 15 0 0 0-11.29-3.76"/><path d="m2 2 20 20"/></svg>
<h1>OFFLINE</h1><p>Halaman ini belum pernah dibuka saat online, jadi belum tersimpan di perangkat. Buka halaman lain yang sudah pernah dikunjungi, atau coba lagi saat koneksi kembali.</p>
<button onclick="location.reload()">Coba lagi</button></div></body></html>`;

self.addEventListener('install', e => {
  e.waitUntil(caches.open(VER).then(c => Promise.all([
    c.put('/__offline', new Response(OFFLINE, {headers: {'Content-Type': 'text/html; charset=utf-8'}})),
    ...STATIC.map(u => c.add(u).catch(() => 0)),
  ])).then(() => self.skipWaiting()));
});

self.addEventListener('activate', e => {
  e.waitUntil((async () => {
    for (const k of await caches.keys()) if (k !== VER) await caches.delete(k);
    await self.clients.claim();
  })());
  warm();
});

async function warm() {
  const c = await caches.open(VER);
  for (const u of PAGES) {
    if (await c.match(u)) continue;
    try { await store(c, new Request(u), await fetch(u, {credentials: 'same-origin'})); } catch (_) { /* offline */ }
  }
}

function store(c, req, res) {
  const ct = (res.headers.get('content-type') || '');
  if (ct.includes('text/html')) return; // HTML no-store: jangan pakai salinan lama (tab/fitur baru hilang)
  if ((res.ok && !res.redirected) || res.type === 'opaque') return c.put(req, res.clone());
}

async function networkFirst(e, req) {
  const c = await caches.open(VER);
  const net = fetch(req).then(res => { store(c, req, res); return res; });
  e.waitUntil(net.catch(() => 0));
  const cached = c.match(req);
  const html = req.mode === 'navigate' || (req.headers.get('accept') || '').includes('text/html');
  if (!html) {
    const slow = new Promise(r => setTimeout(() => cached.then(m => m && r(m)), SLOW_MS));
    try {
      const r = await Promise.race([net, slow]);
      if (r.status >= 500) return (await cached) || r;
      return r;
    } catch (_) {
      const m = await cached;
      if (m) return m;
      return new Response(JSON.stringify({error: 'offline'}), {status: 503, headers: {'Content-Type': 'application/json'}});
    }
  }
  try {
    const r = await net;
    if (r.status >= 500) return (await cached) || r;
    return r;
  } catch (_) {
    const m = await cached;
    if (m) return m;
    if (req.mode === 'navigate') return c.match('/__offline');
    return new Response(JSON.stringify({error: 'offline'}), {status: 503, headers: {'Content-Type': 'application/json'}});
  }
}

async function cacheFirst(e, req) {
  const c = await caches.open(VER);
  const m = await c.match(req);
  const net = fetch(req).then(res => { store(c, req, res); return res; });
  if (m) { e.waitUntil(net.catch(() => 0)); return m; }
  return net;
}

self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const u = new URL(req.url);
  if (u.origin === location.origin) {
    if (/^\/(logout|login)/.test(u.pathname)) e.waitUntil(caches.delete(VER).then(() => caches.open(VER)).then(c =>
      c.put('/__offline', new Response(OFFLINE, {headers: {'Content-Type': 'text/html; charset=utf-8'}}))));
    if (NO_CACHE.test(u.pathname)) return;
    if (STATIC.includes(u.pathname) && u.pathname.endsWith('.png')) return e.respondWith(cacheFirst(e, req));
    return e.respondWith(networkFirst(e, req));
  }
  if (u.hostname === 'unpkg.com') e.respondWith(cacheFirst(e, req));
});
