import { createContext, useContext } from 'react'

export type ToastFn = (text: string, kind?: 'ok' | 'err') => void
export const ToastCtx = createContext<ToastFn>(() => {})
export const useToast = () => useContext(ToastCtx)
