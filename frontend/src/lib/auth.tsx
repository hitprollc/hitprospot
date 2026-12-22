import { useEffect, useState, type ReactNode } from 'react'
import { api, getToken, setToken } from './api'
import { AuthCtx, type User } from './authContext'

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(() => !!getToken())
  const refresh = async () => {
    if (!getToken()) { setUser(null); setLoading(false); return }
    try { setUser(await api<User>('/api/auth/me')) } catch { setUser(null) }
    setLoading(false)
  }
  useEffect(() => {
    if (!getToken()) return
    api<User>('/api/auth/me').then(setUser, () => setUser(null)).finally(() => setLoading(false))
  }, [])
  const login = async (email: string, password: string) => {
    const r = await api<{ access_token: string; user: User }>('/api/auth/login', { body: { email, password } })
    setToken(r.access_token)
    setUser(r.user)
  }
  const logout = () => { setToken(null); setUser(null) }
  return <AuthCtx.Provider value={{ user, loading, login, logout, refresh }}>{children}</AuthCtx.Provider>
}
