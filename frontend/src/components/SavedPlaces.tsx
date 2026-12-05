import { useEffect, useReducer } from 'react'
import { usePush } from '../hooks/usePush'
import { useTranslation } from '../hooks/useTranslation'
import { levelName } from '../lib/levels'
import { LEVELS_EVENT, getReference } from '../lib/placeLevels'
import type { SavedPlace } from '../lib/places'
import { countryName } from '../lib/country'
import { PushSettings } from './PushSettings'
import styles from './SavedPlaces.module.css'

interface SavedPlacesProps {
  places: SavedPlace[]
  currentId: string | null
  onOpen: (place: SavedPlace) => void
  onRemove: (id: string) => void
}

/** The places saved on THIS device (no account), with their last known level. */
export function SavedPlaces({ places, currentId, onOpen, onRemove }: SavedPlacesProps) {
  const { t, lang } = useTranslation()
  const push = usePush(places, lang)
  const [, refresh] = useReducer((n: number) => n + 1, 0)

  // A reference changed (a reading arrived): show the new "last known level".
  useEffect(() => {
    window.addEventListener(LEVELS_EVENT, refresh)
    return () => window.removeEventListener(LEVELS_EVENT, refresh)
  }, [])

  if (places.length === 0) return null

  return (
    <section className={styles.panel} aria-labelledby="saved-places-title" data-testid="saved-places">
      <h2 id="saved-places-title" className={styles.title}>
        {t('places.title')}
      </h2>
      <p className={styles.sub}>{t('places.local')}</p>

      <ul className={styles.list}>
        {places.map((place) => {
          const level = getReference(place.id)
          const where = [place.region, countryName(place.country_code, lang)].filter(Boolean).join(', ')
          return (
            <li key={place.id} className={styles.item} data-testid="saved-place">
              <div className={styles.info}>
                <strong>{place.name}</strong>
                <span className={styles.sub}>{where}</span>
                <span className={styles.level} data-testid="saved-place-level">
                  {level === null
                    ? t('places.noReading')
                    : t('places.lastLevel', { level: `${level} · ${levelName(level, lang)}` })}
                </span>
              </div>
              <div className={styles.actions}>
                <button
                  type="button"
                  className={styles.button}
                  onClick={() => onOpen(place)}
                  aria-label={t('places.openNamed', { name: place.name })}
                  aria-current={place.id === currentId ? 'true' : undefined}
                >
                  {t('places.open')}
                </button>
                <button
                  type="button"
                  className={styles.button}
                  onClick={() => onRemove(place.id)}
                  aria-label={t('places.removeNamed', { name: place.name })}
                >
                  {t('places.remove')}
                </button>
              </div>
            </li>
          )
        })}
      </ul>

      <PushSettings push={push} hasPlaces={places.length > 0} />
    </section>
  )
}