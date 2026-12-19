import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { api, getToken, setToken } from './api'

export type User = { id: number; email: string; full_name: string; role: 'admin' | 'operator' | 'reseller'; language: string; reseller_id: number | null }
type Ctx = { user: User | null; loading: boolean; login: (e: string, p: string) => Promise<void>; logout: () => void; refresh: () => Promise<void> }
const AuthCtx = createContext<Ctx>(null as unknown as Ctx)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)
  const refresh = async () => {
    if (!getToken()) { setUser(null); setLoading(false); return }
    try { setUser(await api<User>('/api/auth/me')) } catch { setUser(null) }
    setLoading(false)
  }
  useEffect(() => { refresh() }, [])
  const login = async (email: string, password: string) => {
    const r = await api<{ access_token: string; user: User }>('/api/auth/login', { body: { email, password } })
    setToken(r.access_token)
    setUser(r.user)
  }
  const logout = () => { setToken(null); setUser(null) }
  return <AuthCtx.Provider value={{ user, loading, login, logout, refresh }}>{children}</AuthCtx.Provider>
}
export const useAuth = () => useContext(AuthCtx)
