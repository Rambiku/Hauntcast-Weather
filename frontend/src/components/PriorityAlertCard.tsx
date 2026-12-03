import { useState, type CSSProperties } from 'react'
import { Link } from 'react-router-dom'
import { useTranslation } from '../hooks/useTranslation'
import { issuedText, hazardName, peakText, periodText, probabilityText, scopeText } from '../lib/alertInfo'
import { LEVEL_META } from '../lib/levels'
import type { HazardAlert, Recommendation } from '../types/api'
import { HazardScene } from './HazardScene'
import styles from './PriorityAlertCard.module.css'

type Phase = 'before' | 'during' | 'after'
const PHASES: Phase[] = ['before', 'during', 'after']

interface PriorityAlertCardProps {
  alert: HazardAlert
  country: string
  recommendations: Recommendation | undefined
}

/** Featured alert: the first one of the backend's priority order. */
export function PriorityAlertCard({ alert, country, recommendations }: PriorityAlertCardProps) {
  const { t, lang } = useTranslation()
  // At danger levels the useful phase is "during"; otherwise start with prevention.
  const [phase, setPhase] = useState<Phase>(alert.level >= 3 ? 'during' : 'before')
  const [index, setIndex] = useState(0)

  const meta = LEVEL_META[alert.level]
  const pillStyle = { '--pill-color': meta.color, '--pill-text': meta.textColor } as CSSProperties
  const items = recommendations?.[phase] ?? []
  const safeIndex = Math.min(index, Math.max(items.length - 1, 0))
  const scope = scopeText(alert, t)
  const peak = peakText(alert, lang, t)
  const issued = issuedText(alert, lang, t)

  const pickPhase = (next: Phase) => {
    setPhase(next)
    setIndex(0)
  }

  return (
    <section className={styles.card} aria-labelledby="priority-title" data-testid="priority-alert">
      <p className={styles.kicker}>{t('priority.title')}</p>
      <header className={styles.header}>
        <HazardScene hazard={alert.hazard} level={alert.level} label={hazardName(alert, t)} />
        <div>
          <h2 id="priority-title" className={styles.title}>
            {hazardName(alert, t)}
          </h2>
          <div className={styles.badges}>
            {/* Color + number + word: the level is never conveyed by color alone. */}
            <span className={styles.pill} style={pillStyle} data-testid="alert-level">
              {alert.level} · {meta.en} / {meta.es}
            </span>
            <span className={`${styles.tag} ${alert.kind === 'official' ? styles.official : styles.estimated}`}>
              {alert.kind === 'official' ? t('alert.official') : t('alert.estimated')}
            </span>
            {alert.intensity && (
              <span className={styles.tag} data-testid="intensity-chip">
                {t('priority.intensity')}: {t(`intensity.${alert.intensity}`)}
              </span>
            )}
          </div>
        </div>
      </header>

      <p className={styles.alertTitle}>{alert.title}</p>

      {alert.official_recommendation && (
        <div className={styles.officialAdvice} data-testid="priority-official-advice">
          <strong>{t('alert.officialAdvice')}</strong>
          <p>{alert.official_recommendation}</p>
        </div>
      )}

      <dl className={styles.facts}>
        <dt>{t('period.label')}</dt>
        <dd data-testid="priority-period">
          {periodText(alert, lang, t)}
          {peak && <span className={styles.sub}>{peak}</span>}
        </dd>
        <dt>{t('probability.label')}</dt>
        <dd data-testid="priority-probability">{probabilityText(alert, t)}</dd>
        {scope && (
          <>
            <dt>{t('scope.label')}</dt>
            <dd data-testid="priority-scope">
              {scope}
              {alert.area_name && <span className={styles.sub}>{alert.area_name}</span>}
            </dd>
          </>
        )}
        <dt>{t('alert.sourceLabel')}</dt>
        <dd>
          {alert.source}
          {issued && <span className={styles.sub}>{issued}</span>}
        </dd>
      </dl>

      <div className={styles.recs} data-testid="priority-recs">
        <h3 className={styles.recsTitle}>{t('recs.title')}</h3>
        <div className={styles.phases} role="group" aria-label={t('recs.phase')}>
          {PHASES.map((p) => (
            <button
              key={p}
              type="button"
              className={styles.phase}
              aria-pressed={p === phase}
              onClick={() => pickPhase(p)}
            >
              {t(`alert.${p}`)}
            </button>
          ))}
        </div>
        {items.length > 0 ? (
          <>
            <p className={styles.step} aria-live="polite" data-testid="priority-step">
              {items[safeIndex]}
            </p>
            <div className={styles.stepper}>
              <button type="button" onClick={() => setIndex(safeIndex - 1)} disabled={safeIndex === 0}>
                {t('recs.prev')}
              </button>
              <span>{t('recs.position', { n: safeIndex + 1, total: items.length })}</span>
              <button
                type="button"
                onClick={() => setIndex(safeIndex + 1)}
                disabled={safeIndex >= items.length - 1}
              >
                {t('recs.next')}
              </button>
            </div>
            {recommendations && (
              <p className={styles.sub}>{t('alert.recsSource', { source: recommendations.source })}</p>
            )}
          </>
        ) : (
          <p className={styles.sub}>{t('recs.none')}</p>
        )}
      </div>

      <Link
        to={`/alert/${encodeURIComponent(alert.id)}`}
        state={{ alert, country }}
        className={styles.readAll}
        data-testid="priority-read-all"
      >
        {t('recs.all')}
      </Link>
    </section>
  )
}
