export async function call<T = any>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const data = await res.json().catch(() => null)
  if (!res.ok) throw new Error((data && (typeof data.detail === 'string' ? data.detail : data.detail?.[0]?.msg)) || `HTTP ${res.status}`)
  return data as T
}

export const fmtDuration = (s: number, d: string) => {
  const days = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60)
  return days ? `${days}${d} ${h}h` : h ? `${h}h ${String(m).padStart(2, '0')}min` : `${m} min`
}

export const fmtBytes = (n: number) => {
  const u = ['o', 'Ko', 'Mo', 'Go', 'To']
  let i = 0
  let v = n
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++ }
  return `${v.toFixed(v >= 10 || i === 0 ? 0 : 1)} ${u[i]}`
}

export const money = (v: number, cur: string) => cur === 'USD' ? `$${v.toFixed(2)}` : `${Math.round(v).toLocaleString('fr-FR')} HTG`

/** Clé publique VAPID (base64url) → tableau d'octets pour PushManager.subscribe */
export function vapidKey(b64: string) {
  const pad = '='.repeat((4 - (b64.length % 4)) % 4)
  const raw = atob((b64 + pad).replace(/-/g, '+').replace(/_/g, '/'))
  return Uint8Array.from(raw, (c) => c.charCodeAt(0))
}
