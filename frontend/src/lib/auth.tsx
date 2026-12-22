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
  /** Renvoie le jeton intermédiaire si la double authentification est demandée. */
  const login = async (email: string, password: string) => {
    const r = await api<{ access_token: string; user: User; mfa_required?: boolean; mfa_token?: string }>('/api/auth/login', { body: { email, password } })
    if (r.mfa_required) return r.mfa_token ?? ''
    setToken(r.access_token)
    setUser(r.user)
    return null
  }
  const loginMfa = async (mfa_token: string, code: string) => {
    const r = await api<{ access_token: string; user: User }>('/api/auth/login/2fa', { body: { mfa_token, code } })
    setToken(r.access_token)
    setUser(r.user)
  }
  const logout = () => { setToken(null); setUser(null) }
  return <AuthCtx.Provider value={{ user, loading, login, loginMfa, logout, refresh }}>{children}</AuthCtx.Provider>
}
