import { useContext } from 'react'
import { LanguageContext } from '../context/language'
import { useTranslation } from '../hooks/useTranslation'
import styles from './LanguageToggle.module.css'

/**
 * Shows the name of the language you would switch TO, written in that language
 * ("Español" / "English"). The visible text is the accessible name (no
 * aria-label), and `lang` makes screen readers pronounce it correctly.
 */
export function LanguageToggle() {
  const { lang, setLang } = useContext(LanguageContext)
  const { t } = useTranslation()
  return (
    <button
      type="button"
      className={styles.toggle}
      lang={lang === 'en' ? 'es' : 'en'}
      onClick={() => setLang(lang === 'en' ? 'es' : 'en')}
    >
      {t('lang.toggle')}
    </button>
  )
}
