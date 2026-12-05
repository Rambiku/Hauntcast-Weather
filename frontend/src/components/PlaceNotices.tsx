import { Link } from 'react-router-dom'
import { usePlaces } from '../context/places'
import { useTranslation } from '../hooks/useTranslation'
import { levelName } from '../lib/levels'
import styles from './PlaceNotices.module.css'

/**
 * "Risk of <place> rose from X to Y". Rendered by the app shell, so it appears on every screen.
 * Each notice can open its place, open the alert detail (when it has one) or be dismissed.
 */
export function PlaceNotices() {
  const { t, lang } = useTranslation()
  const { notices, dismissNotice, openPlace } = usePlaces()
  if (notices.length === 0) return null

  return (
    <section className={styles.list} aria-label={t('notice.title')} data-testid="place-notices">
      {notices.map((notice) => (
        <div key={notice.id} className={styles.notice} role="alert" data-testid="place-notice">
          <p className={styles.text}>
            <span aria-hidden="true">⚠ </span>
            {t('notice.rose', {
              place: notice.place_name,
              from: `${notice.from} · ${levelName(notice.from, lang)}`,
              to: `${notice.to} · ${levelName(notice.to, lang)}`,
            })}
          </p>
          <div className={styles.actions}>
            <button
              type="button"
              className={styles.button}
              onClick={() => {
                dismissNotice(notice.id)
                openPlace(notice.place_id)
              }}
              data-testid="place-notice-open"
            >
              {t('notice.open')}
            </button>
            {notice.alert && (
              <Link
                to={{ pathname: `/alert/${encodeURIComponent(notice.alert.id)}` }}
                state={{ alert: notice.alert, country: notice.country_code }}
                className={styles.link}
                data-testid="place-notice-details"
              >
                {t('notice.details')}
              </Link>
            )}
            <button type="button" className={styles.button} onClick={() => dismissNotice(notice.id)}>
              {t('dismiss')}
            </button>
          </div>
        </div>
      ))}
    </section>
  )
}
