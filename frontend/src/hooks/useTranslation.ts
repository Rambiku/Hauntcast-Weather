import { useCallback, useContext } from 'react'
import { LanguageContext } from '../context/language'
import en from '../i18n/en.json'
import es from '../i18n/es.json'

const DICTIONARIES: Record<string, Record<string, string>> = { en, es }

export type TranslateFn = (key: string, vars?: Record<string, string | number>) => string

export function useTranslation(): { t: TranslateFn; lang: 'en' | 'es' } {
  const { lang } = useContext(LanguageContext)

  const t = useCallback<TranslateFn>(
    (key, vars) => {
      // Fall back to English, then to the key itself, so a missing string
      // never renders as an empty node.
      const template = DICTIONARIES[lang][key] ?? DICTIONARIES.en[key] ?? key
      if (!vars) return template
      return template.replace(/\{(\w+)\}/g, (_, name: string) =>
        name in vars ? String(vars[name]) : `{${name}}`,
      )
    },
    [lang],
  )

  return { t, lang }
}
