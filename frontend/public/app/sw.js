/* Application client HitProSpot : interface hors ligne + alertes d'expiration (Web Push).
 * Aucune donnée n'est mise en cache ici : /api passe toujours par le réseau. */
const CACHE = 'hps-client-v1'
const SHELL = ['/app/', '/app/manifest.webmanifest', '/favicon.svg', '/icons/icon-192.png']
const assetsOf = (html) => [...html.matchAll(/(?:src|href)="(\/assets\/[^"]+)"/g)].map((m) => m[1])

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then(async (c) => {
    await c.addAll(SHELL)
    await c.addAll(assetsOf(await (await c.match('/app/')).text()))
  }).then(() => self.skipWaiting()))
})

self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k.startsWith('hps-client') && k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()))
})

self.addEventListener('fetch', (e) => {
  const req = e.request
  const url = new URL(req.url)
  if (req.method !== 'GET' || url.origin !== self.location.origin || url.pathname.startsWith('/api/')) return
  if (req.mode === 'navigate' && url.pathname.startsWith('/app')) {
    e.respondWith(fetch(req).then((res) => {
      if (res.ok) {
        const copy = res.clone()
        caches.open(CACHE).then(async (c) => { await c.put('/app/', copy.clone()); await c.addAll(assetsOf(await copy.text())).catch(() => undefined) })
      }
      return res
    }).catch(() => caches.match('/app/')))
    return
  }
  if (url.pathname.startsWith('/assets/') || url.pathname.startsWith('/icons/') || url.pathname === '/favicon.svg') {
    e.respondWith(caches.match(req).then((hit) => hit || fetch(req)))
  }
})

self.addEventListener('push', (e) => {
  let d = {}
  try { d = e.data ? e.data.json() : {} } catch { d = { body: e.data && e.data.text() } }
  e.waitUntil(self.registration.showNotification(d.title || 'Wi-Fi', {
    body: d.body || '', tag: d.tag, icon: '/icons/icon-192.png', badge: '/icons/icon-192.png', data: { url: d.url || '/app/' },
  }))
})

self.addEventListener('notificationclick', (e) => {
  e.notification.close()
  const url = (e.notification.data && e.notification.data.url) || '/app/'
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((list) => {
    for (const c of list) if (c.url.includes('/app') && 'focus' in c) { c.navigate(url); return c.focus() }
    return self.clients.openWindow(url)
  }))
})
