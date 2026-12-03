import { createContext } from 'react'

export type Lang = 'en' | 'es'

export interface LanguageContextValue {
  lang: Lang
  setLang: (lang: Lang) => void
}

// Default (no provider mounted, e.g. isolated component tests): English.
export const LanguageContext = createContext<LanguageContextValue>({
  lang: 'en',
  setLang: () => {},
})
