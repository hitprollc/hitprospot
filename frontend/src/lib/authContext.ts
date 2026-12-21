import { createContext, useContext } from 'react'

export type User = { id: number; email: string; full_name: string; role: 'admin' | 'operator' | 'reseller'; language: string; reseller_id: number | null }
export type AuthState = { user: User | null; loading: boolean; login: (e: string, p: string) => Promise<void>; logout: () => void; refresh: () => Promise<void> }
export const AuthCtx = createContext<AuthState>(null as unknown as AuthState)
export const useAuth = () => useContext(AuthCtx)
