// 纯静态离线缓存：应用外壳 + 按需缓存的课程数据与音频
const CACHE = 'slow-english-static-v5';
const SHELL = ['./', './index.html', './manifest.json', './icon.svg', './icon-192.png', './icon-512.png', './icon-180.png', './data/catalog.js'];

self.addEventListener('install', e => {
  e.waitUntil(
    caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', e => {
  e.waitUntil(
    caches.keys()
      .then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

// 从完整缓存响应中切出 Range 片段，保证离线时音频也能逐句跳转
async function sliceRange(full, req) {
  const buf = await full.arrayBuffer();
  const range = req.headers.get('range') || '';
  const m = /bytes=(\d*)-(\d*)/.exec(range);
  const type = full.headers.get('Content-Type') || 'audio/mp4';
  if (!m) {
    return new Response(buf, {
      status: 200,
      headers: { 'Content-Type': type, 'Accept-Ranges': 'bytes', 'Content-Length': String(buf.byteLength) }
    });
  }
  let start = m[1] ? parseInt(m[1], 10) : 0;
  let end = m[2] ? parseInt(m[2], 10) : buf.byteLength - 1;
  if (isNaN(start)) start = 0;
  if (isNaN(end) || end >= buf.byteLength) end = buf.byteLength - 1;
  if (start > end || start >= buf.byteLength) return new Response(null, { status: 416 });
  return new Response(buf.slice(start, end + 1), {
    status: 206,
    headers: {
      'Content-Type': type,
      'Accept-Ranges': 'bytes',
      'Content-Range': `bytes ${start}-${end}/${buf.byteLength}`,
      'Content-Length': String(end - start + 1)
    }
  });
}

self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  const isAudio = url.pathname.toLowerCase().endsWith('.m4a');
  const isData = url.pathname.toLowerCase().includes('/data/') && url.pathname.endsWith('.js');

  e.respondWith((async () => {
    const cached = await caches.match(req);
    if (cached) return req.headers.has('range') ? sliceRange(cached, req) : cached;

    // 音频的 Range 请求不写缓存，避免把不完整的 206 片段当成整集缓存
    if (isAudio && req.headers.has('range')) return fetch(req);

    const res = await fetch(req);
    if (res.ok && (isAudio || isData)) {
      const copy = res.clone();
      caches.open(CACHE).then(c => c.put(req, copy));
    }
    return res;
  })());
});
