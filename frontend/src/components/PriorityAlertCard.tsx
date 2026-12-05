import { useState, type CSSProperties } from 'react'
import { Link } from 'react-router-dom'
import { useTranslation } from '../hooks/useTranslation'
import {
  alertTitle,
  hazardName,
  issuedText,
  kindLabel,
  peakText,
  periodText,
  probabilityText,
  scopeText,
  sourceName,
} from '../lib/alertInfo'
import { demoSearch, isSimulated } from '../lib/demo'
import { localizedActions } from '../lib/recommendations'
import { LEVEL_META } from '../lib/levels'
import type { HazardAlert, Recommendation } from '../types/api'
import { HazardScene } from './HazardScene'
import { RecsCarousel } from './RecsCarousel'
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
  // Chosen at render time: switching language updates the carousel at once.
  const items = localizedActions(recommendations, phase, lang)
  const simulated = isSimulated(alert)
  const safeIndex = Math.min(index, Math.max(items.length - 1, 0))
  const scope = scopeText(alert, t)
  const peak = peakText(alert, lang, t)
  const issued = issuedText(alert, lang, t)

  const pickPhase = (next: Phase) => {
    setPhase(next)
    setIndex(0)
  }

  return (
    <section
      className={styles.card}
      style={pillStyle}
      aria-labelledby="priority-title"
      data-testid="priority-alert"
    >
      {/* Left: what is happening. Right (wide screens): what to do. */}
      <div className={styles.info}>
        <p className={styles.kicker}>{t('priority.title')}</p>
        <header className={styles.header}>
          <HazardScene hazard={alert.hazard} level={alert.level} label={hazardName(alert, t)} />
          <div>
            <h2 id="priority-title" className={styles.title}>
              {hazardName(alert, t)}
            </h2>
            <div className={styles.badges}>
              {/* Color + number + word: the level is never conveyed by color alone. */}
              <span className={styles.pill} data-testid="alert-level">
                {alert.level} · {meta.en} / {meta.es}
              </span>
              <span
                className={`${styles.tag} ${simulated ? styles.simulated : alert.kind === 'official' ? styles.official : styles.estimated}`}
                data-testid="alert-kind"
              >
                {kindLabel(alert, t)}
              </span>
              {alert.intensity && (
                <span className={styles.tag} data-testid="intensity-chip">
                  {t('priority.intensity')}: {t(`intensity.${alert.intensity}`)}
                </span>
              )}
            </div>
          </div>
        </header>

        <p className={styles.alertTitle}>{alertTitle(alert, t)}</p>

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
            {sourceName(alert, t)}
            {issued && <span className={styles.sub}>{issued}</span>}
          </dd>
        </dl>
      </div>

      <div className={styles.side}>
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
              <RecsCarousel key={phase} items={items} index={safeIndex} onIndexChange={setIndex} />
              {recommendations && (
                <p className={styles.sub}>{t('alert.recsSource', { source: recommendations.source })}</p>
              )}
            </>
          ) : (
            <p className={styles.sub}>{t('recs.none')}</p>
          )}
        </div>

        <Link
          to={{ pathname: `/alert/${encodeURIComponent(alert.id)}`, search: demoSearch() }}
          state={{ alert, country }}
          className={styles.readAll}
          data-testid="priority-read-all"
        >
          {t('recs.all')}
          <span aria-hidden="true"> →</span>
        </Link>
      </div>
    </section>
  )
}
