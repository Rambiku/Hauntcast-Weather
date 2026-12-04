import type { CSSProperties } from 'react'
import { Link } from 'react-router-dom'
import { useTranslation } from '../hooks/useTranslation'
import { LEVEL_META } from '../lib/levels'
import { hazardName, periodText, scopeText } from '../lib/alertInfo'
import type { HazardAlert } from '../types/api'
import { HazardScene } from './HazardScene'
import styles from './AlertCard.module.css'

interface AlertCardProps {
  alert: HazardAlert
  country: string
  /** One-line row (small picture, name and level) for lists inside another card. */
  compact?: boolean
}

export function AlertCard({ alert, country, compact = false }: AlertCardProps) {
  const { t, lang } = useTranslation()
  const meta = LEVEL_META[alert.level]
  const pillStyle = {
    '--pill-color': meta.color,
    '--pill-text': meta.textColor,
  } as CSSProperties

  return (
    <Link
      to={`/alert/${encodeURIComponent(alert.id)}`}
      state={{ alert, country }}
      className={`${styles.card} ${compact ? styles.compact : ''}`}
      data-testid="alert-card"
    >
      <HazardScene hazard={alert.hazard} level={alert.level} label={hazardName(alert, t)} />
      <div className={styles.body}>
        <h3 className={styles.title}>{hazardName(alert, t)}</h3>
        <div className={styles.badges}>
          {/* Color + number + word: level is never conveyed by color alone. */}
          <span className={styles.pill} style={pillStyle}>
            {alert.level} · {meta.en} / {meta.es}
          </span>
          <span
            className={`${styles.kind} ${alert.kind === 'official' ? styles.official : styles.estimated}`}
          >
            {alert.kind === 'official' ? t('alert.official') : t('alert.estimated')}
          </span>
        </div>
        {!compact && (
          <>
            <p className={styles.meta}>
              {t('alert.source', { source: alert.source })} · {periodText(alert, lang, t)}
            </p>
            {scopeText(alert, t) && <p className={styles.meta}>{scopeText(alert, t)}</p>}
          </>
        )}
      </div>
      {compact && (
        <svg className={styles.chevron} viewBox="0 0 24 24" aria-hidden="true">
          <path d="M9 5l7 7-7 7" />
        </svg>
      )}
    </Link>
  )
}
