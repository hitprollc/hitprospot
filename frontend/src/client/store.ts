/** Données gardées sur le téléphone (aucun compte) : lieu choisi, codes, commandes en cours. */
import type { Lang } from './i18n'

export type SavedCode = { router_id: number; code: string; password: string; added: number }
export type Order = { order_id: string; token: string; router_id: number; created: number; renewal?: boolean }
export type State = { routerId: number | null; lang: Lang; codes: SavedCode[]; orders: Order[]; notify: boolean }

const KEY = 'hps_client_v1'

export function load(): State {
  try {
    const s = JSON.parse(localStorage.getItem(KEY) || '{}')
    return { routerId: s.routerId ?? null, lang: s.lang ?? 'ht', codes: s.codes ?? [], orders: s.orders ?? [], notify: !!s.notify }
  } catch {
    return { routerId: null, lang: 'ht', codes: [], orders: [], notify: false }
  }
}

export function save(s: State) {
  localStorage.setItem(KEY, JSON.stringify(s))
}

export function addCode(s: State, c: Omit<SavedCode, 'added'>): State {
  const codes = s.codes.filter((x) => !(x.router_id === c.router_id && x.code === c.code))
  return { ...s, codes: [{ ...c, added: Date.now() }, ...codes].slice(0, 10) }
}
