import { createContext, useContext } from 'react'

export type Lang = 'fr' | 'en' | 'ht'
export type Currency = 'HTG' | 'USD'
export type I18nState = { lang: Lang; setLang: (l: Lang) => void; t: (k: string) => string; currency: Currency; setCurrency: (c: Currency) => void }
export const I18nCtx = createContext<I18nState>(null as unknown as I18nState)
export const useI18n = () => useContext(I18nCtx)
