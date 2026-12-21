import type { Lang } from './i18nContext'

const LOCALE: Record<Lang, string> = { fr: 'fr-FR', en: 'en-US', ht: 'fr-HT' }

export function money(amount: number | string, currency: 'HTG' | 'USD', lang: Lang = 'fr') {
  const n = Number(amount || 0)
  if (currency === 'USD') return new Intl.NumberFormat(LOCALE[lang], { style: 'currency', currency: 'USD' }).format(n)
  return new Intl.NumberFormat(LOCALE[lang], { maximumFractionDigits: 0 }).format(n) + ' HTG'
}

export function bytes(n: number) {
  if (!n) return '0'
  const u = ['o', 'Ko', 'Mo', 'Go', 'To']
  let i = 0
  let v = n
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++ }
  return `${v.toFixed(v < 10 && i > 0 ? 1 : 0)} ${u[i]}`
}

export function duration(sec: number) {
  if (!sec) return '—'
  const d = Math.floor(sec / 86400), h = Math.floor((sec % 86400) / 3600), m = Math.floor((sec % 3600) / 60)
  if (d) return `${d}j ${h}h`
  if (h) return `${h}h ${m}m`
  return `${m}m ${Math.floor(sec % 60)}s`
}

export function planDuration(sec: number, t: (k: string) => string) {
  if (!sec) return t('unlimited')
  if (sec % 86400 === 0) return `${sec / 86400} ${t('days_short')}`
  if (sec % 3600 === 0) return `${sec / 3600} h`
  return `${Math.round(sec / 60)} min`
}

export function dateTime(v: string | null | undefined, lang: Lang = 'fr') {
  if (!v) return '—'
  return new Date(v).toLocaleString(LOCALE[lang], { dateStyle: 'short', timeStyle: 'short' })
}

export function rate(r: string) {
  const m = /^(\d+(?:\.\d+)?)([kMG]?)$/.exec(r)
  if (!m) return r
  return `${m[1]} ${({ k: 'kbps', M: 'Mbps', G: 'Gbps', '': 'bps' } as Record<string, string>)[m[2]]}`
}
