import { useCallback, useEffect, useState } from 'react'
import { api } from './api'

export function useFetch<T>(path: string | null, deps: unknown[] = [], intervalMs = 0) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(!!path)
  const reload = useCallback(async () => {
    if (!path) return
    setLoading(true)
    try { setData(await api<T>(path)); setError(null) } catch (e: any) { setError(e.message) }
    setLoading(false)
  }, [path])
  useEffect(() => {
    if (!path) return
    let alive = true
    // l'état n'est mis à jour que dans les rappels de la requête (jamais de façon synchrone)
    const run = () => api<T>(path).then(
      (d) => { if (alive) { setData(d); setError(null); setLoading(false) } },
      (e) => { if (alive) { setError(e.message); setLoading(false) } },
    )
    run()
    const id = intervalMs ? setInterval(run, intervalMs) : undefined
    return () => { alive = false; if (id) clearInterval(id) }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, intervalMs, ...deps])
  return { data, error, loading, reload, setData }
}
