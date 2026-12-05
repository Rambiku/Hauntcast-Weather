import { useTranslation } from '../hooks/useTranslation'
import type { LocationOrigin, PositionError } from '../hooks/useLocation'
import { formatAccuracy } from '../lib/geo'
import { PLACES_LIMIT } from '../lib/places'
import styles from './LocationBar.module.css'

interface LocationBarProps {
  name: string
  origin: LocationOrigin
  accuracyM: number | null
  refreshing: boolean
  refreshError: PositionError | null
  onUpdate: () => void
  /** Save / remove this place (hidden when absent, for example in demo mode). */
  save?: { saved: boolean; disabled: boolean; onToggle: () => void }
}

export function LocationBar({
  name,
  origin,
  accuracyM,
  refreshing,
  refreshError,
  onUpdate,
  save,
}: LocationBarProps) {
  const { t } = useTranslation()
  const accuracy = origin === 'gps' && accuracyM !== null ? formatAccuracy(accuracyM) : ''

  return (
    <section className={styles.bar} aria-label={t('location.title')} data-testid="location-bar">
      <svg className={styles.pin} viewBox="0 0 24 24" aria-hidden="true">
        <path d="M12 21s-7-6.2-7-11.5a7 7 0 0 1 14 0C19 14.8 12 21 12 21z" />
        <circle cx="12" cy="9.5" r="2.6" />
      </svg>
      <div className={styles.info}>
        <p className={styles.name} data-testid="location-name">
          {name}
        </p>
        <p className={styles.origin}>
          <span className={styles.chip} data-testid="location-origin">
            {t(`location.origin.${origin}`)}
          </span>
          {accuracy && (
            <span data-testid="location-accuracy">{t('location.accuracy', { value: accuracy })}</span>
          )}
        </p>
      </div>
      {save && (
        <button
          type="button"
          className={styles.save}
          aria-pressed={save.saved}
          onClick={save.onToggle}
          disabled={save.disabled}
          data-testid="save-place"
        >
          <span aria-hidden="true">{save.saved ? '★ ' : '☆ '}</span>
          {save.saved ? t('places.unsave') : t('places.save')}
        </button>
      )}
      <button type="button" className={styles.update} onClick={onUpdate} disabled={refreshing}>
        {refreshing
          ? t('location.updating')
          : origin === 'search'
            ? t('location.back')
            : t('location.update')}
      </button>
      {save?.disabled && !save.saved && (
        <p className={styles.hint} data-testid="save-limit">
          {t('places.limit', { max: PLACES_LIMIT })}
        </p>
      )}
      {refreshError && (
        <p className={styles.error} role="alert" data-testid="location-error">
          {t(`location.error.${refreshError}`)}
        </p>
      )}
    </section>
  )
}
