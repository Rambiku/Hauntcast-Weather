import { useState } from 'react'
import type { FormEvent } from 'react'
import { searchCities } from '../api/client'
import { useTranslation } from '../hooks/useTranslation'
import { countryName } from '../lib/country'
import type { LocationResult } from '../types/api'
import styles from './CitySearch.module.css'

interface CitySearchProps {
  onSelect: (location: LocationResult) => void
  /** Show the "location is off" explanation above the form. */
  explain?: boolean
}

export function CitySearch({ onSelect, explain = false }: CitySearchProps) {
  const { t, lang } = useTranslation()
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<LocationResult[] | null>(null)
  const [failed, setFailed] = useState(false)
  const [busy, setBusy] = useState(false)

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    const q = query.trim()
    if (q.length < 2) return
    setBusy(true)
    setFailed(false)
    try {
      setResults(await searchCities(q))
    } catch {
      setResults(null)
      setFailed(true)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className={styles.box} aria-labelledby="city-search-title">
      <h2 id="city-search-title" className={styles.title}>
        {t('search.title')}
      </h2>
      {explain && <p className={styles.explain}>{t('search.explain')}</p>}
      <form className={styles.form} onSubmit={submit}>
        <label className={styles.srOnly} htmlFor="city-input">
          {t('search.placeholder')}
        </label>
        <input
          id="city-input"
          className={styles.input}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={t('search.placeholder')}
          autoComplete="off"
        />
        <button type="submit" className={styles.button} disabled={busy}>
          {t('search.button')}
        </button>
      </form>

      {failed && (
        <p role="alert" className={styles.error}>
          {t('search.error')}
        </p>
      )}
      {results && results.length === 0 && <p>{t('search.noResults')}</p>}
      {results && results.length > 0 && (
        <ul className={styles.results}>
          {results.map((r) => (
            <li key={`${r.name}-${r.lat}-${r.lon}`}>
              <button type="button" className={styles.result} onClick={() => onSelect(r)}>
                {r.name}
                {r.region ? `, ${r.region}` : ''} ({countryName(r.country_code, lang)})
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
