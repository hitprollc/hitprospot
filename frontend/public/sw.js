/* HitProSpot : service worker minimal (application installable, interface disponible hors ligne).
 * Seule l'interface est mise en cache. Les appels /api, le portail captif et l'achat en ligne
 * passent toujours par le réseau : aucune donnée (codes, ventes, jetons) n'est stockée ici. */
const CACHE = 'hps-shell-v1'
const SHELL = ['/', '/favicon.svg', '/manifest.webmanifest', '/icons/icon-192.png']
const NETWORK_ONLY = ['/api/', '/portal/', '/buy', '/app']

// Fichiers JS/CSS de la page (noms à empreinte générés par Vite), lus dans index.html
const assetsOf = (html) => [...html.matchAll(/(?:src|href)="(\/assets\/[^"]+)"/g)].map((m) => m[1])

self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then(async (c) => {
    await c.addAll(SHELL)
    const html = await (await c.match('/')).text()
    await c.addAll(assetsOf(html))
  }).then(() => self.skipWaiting()))
})

self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()))
})

self.addEventListener('fetch', (e) => {
  const req = e.request
  const url = new URL(req.url)
  if (req.method !== 'GET' || url.origin !== self.location.origin || NETWORK_ONLY.some((p) => url.pathname.startsWith(p))) return
  if (req.mode === 'navigate') {
    // page : réseau d'abord (toujours la dernière version), copie en cache pour le hors-ligne
    e.respondWith(fetch(req).then((res) => {
      if (res.ok) {
        const copy = res.clone()
        // nouvelle version : met en cache la page et ses fichiers pour le hors-ligne
        caches.open(CACHE).then(async (c) => { await c.put('/', copy.clone()); await c.addAll(assetsOf(await copy.text())).catch(() => undefined) })
      }
      return res
    }).catch(() => caches.match('/')))
    return
  }
  if (url.pathname.startsWith('/assets/') || url.pathname.startsWith('/icons/')) {
    // fichiers versionnés par Vite (nom avec empreinte) : cache d'abord
    e.respondWith(caches.match(req).then((hit) => hit || fetch(req).then((res) => {
      if (res.ok) { const copy = res.clone(); caches.open(CACHE).then((c) => c.put(req, copy)) }
      return res
    })))
    return
  }
  // autres fichiers de l'interface (logo, manifeste) : réseau, sinon copie en cache
  e.respondWith(fetch(req).catch(() => caches.match(req)))
})
