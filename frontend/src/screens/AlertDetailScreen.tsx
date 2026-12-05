import { useEffect, useMemo, useState } from 'react'
import { Link, useLocation as useRouterLocation, useParams } from 'react-router-dom'
import { ApiError, fetchRecommendations } from '../api/client'
import { HazardScene } from '../components/HazardScene'
import { RiskBadge } from '../components/RiskBadge'
import { useTranslation } from '../hooks/useTranslation'
import { describeError } from '../hooks/useRisk'
import { loadRisk } from '../lib/riskStore'
import {
  alertDescription,
  hazardName,
  issuedText,
  kindLabel,
  peakText,
  periodText,
  probabilityText,
  scopeText,
  sourceName,
} from '../lib/alertInfo'
import { buildDemoRisk, demoParams, demoSearch, isSimulated } from '../lib/demo'
import { findNoticeAlert } from '../lib/placeLevels'
import { localizedActions } from '../lib/recommendations'
import type { HazardAlert, Recommendation } from '../types/api'
import styles from './AlertDetailScreen.module.css'

interface RouterState {
  alert?: HazardAlert
  country?: string
}

type RecsState =
  | { status: 'loading' }
  | { status: 'ready'; recs: Recommendation }
  | { status: 'none' }
  | { status: 'error'; message: string }

function Phase({ title, items }: { title: string; items: string[] }) {
  if (items.length === 0) return null
  return (
    <section className={styles.phase}>
      <h3>{title}</h3>
      <ul>
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </section>
  )
}

export function AlertDetailScreen() {
  const { t, lang } = useTranslation()
  const { id } = useParams()
  const state = (useRouterLocation().state ?? {}) as RouterState

  // The alert normally arrives through router state; after a reload we fall
  // back to the last risk response kept in sessionStorage.
  const stored = useMemo(() => loadRisk(), [])
  const alert = useMemo<HazardAlert | undefined>(() => {
    if (state.alert && state.alert.id === id) return state.alert
    const known = stored?.alerts.find((a) => a.id === id)
    if (known) return known
    // The alert of a saved place's notice (that place is not the one in the saved response).
    const fromNotice = id ? findNoticeAlert(id) : null
    if (fromNotice) return fromNotice.alert
    // A shared or reopened demo link (`?demo=...`) can rebuild its simulated alert.
    const demo = demoParams()
    return demo ? buildDemoRisk(demo, null).alerts.find((a) => a.id === id) : undefined
  }, [state.alert, stored, id])
  const country =
    state.country ??
    (alert && id ? findNoticeAlert(id)?.country : undefined) ??
    stored?.location.country_code ??
    (alert && isSimulated(alert) ? 'PE' : undefined)

  // Recommendations already travel inside the risk response; only call the
  // endpoint when they are missing there.
  const fromRisk = alert ? stored?.recommendations[alert.hazard] : undefined
  const [fetched, setFetched] = useState<RecsState>({ status: 'loading' })

  useEffect(() => {
    if (!alert || fromRisk || !country) return
    let cancelled = false
    fetchRecommendations(alert.hazard, country)
      .then((recs) => !cancelled && setFetched({ status: 'ready', recs }))
      .catch((err: unknown) => {
        if (cancelled) return
        // 404 means "no data for this hazard/country", not a failure.
        if (err instanceof ApiError && err.status === 404) setFetched({ status: 'none' })
        else setFetched({ status: 'error', message: describeError(err) })
      })
    return () => {
      cancelled = true
    }
  }, [alert, fromRisk, country])

  // Without a country we cannot ask the endpoint, so there is nothing to show.
  const recsState: RecsState = fromRisk
    ? { status: 'ready', recs: fromRisk }
    : !country
      ? { status: 'none' }
      : fetched

  if (!alert) {
    return (
      <div className={styles.screen}>
        <Link to={{ pathname: '/', search: demoSearch() }} className={styles.back}>
          {t('alert.back')}
        </Link>
        <p role="alert">{t('alert.notFound')}</p>
      </div>
    )
  }

  return (
    <article className={styles.screen}>
      <Link to={{ pathname: '/', search: demoSearch() }} className={styles.back}>
        {t('alert.back')}
      </Link>

      <header className={styles.header}>
        <HazardScene hazard={alert.hazard} level={alert.level} label={hazardName(alert, t)} />
        <div>
          <h2 className={styles.title}>{hazardName(alert, t)}</h2>
          <RiskBadge level={alert.level} />
          {alert.intensity && (
            <p className={styles.muted} data-testid="detail-intensity">
              {t('priority.intensity')}: {t(`intensity.${alert.intensity}`)}. {t('alert.intensityNote')}
            </p>
          )}
          <p className={styles.kindLine}>
            <span
              className={`${styles.kindTag} ${isSimulated(alert) ? styles.simulated : ''}`}
              data-testid="alert-kind"
            >
              {kindLabel(alert, t)}
            </span>
          </p>
          <p className={styles.muted} data-testid="alert-kind-note">
            {isSimulated(alert)
              ? t('alert.simulated.note')
              : alert.kind === 'official'
                ? t('alert.official.note')
                : t('alert.estimated.note')}
          </p>
        </div>
      </header>

      {/* Official text is shown exactly as the source published it. */}
      <p className={styles.description}>{alertDescription(alert, t)}</p>

      {alert.official_recommendation && (
        <section className={styles.official} data-testid="official-advice">
          <h3>{t('alert.officialAdvice')}</h3>
          <p>{alert.official_recommendation}</p>
        </section>
      )}

      <dl className={styles.facts}>
        {alert.area_name && (
          <>
            <dt>{t('alert.area')}</dt>
            <dd>{alert.area_name}</dd>
          </>
        )}
        {scopeText(alert, t) && (
          <>
            <dt>{t('scope.label')}</dt>
            <dd data-testid="detail-scope">{scopeText(alert, t)}</dd>
          </>
        )}
        <dt>{t('period.label')}</dt>
        <dd data-testid="detail-period">
          {periodText(alert, lang, t)}
          {peakText(alert, lang, t) && <span className={styles.muted}> · {peakText(alert, lang, t)}</span>}
        </dd>
        <dt>{t('probability.label')}</dt>
        <dd data-testid="detail-probability">{probabilityText(alert, t)}</dd>
        <dt>{t('alert.sourceLabel')}</dt>
        <dd>
          {sourceName(alert, t)}
          {issuedText(alert, lang, t) && <span className={styles.muted}> · {issuedText(alert, lang, t)}</span>}
        </dd>
        {alert.source_url && (
          <>
            <dt>{t('alert.moreInfo')}</dt>
            <dd>
              <a href={alert.source_url} target="_blank" rel="noreferrer noopener">
                {alert.source_url}
              </a>
            </dd>
          </>
        )}
      </dl>

      {recsState.status === 'loading' && <p>{t('alert.recsLoading')}</p>}
      {recsState.status === 'none' && <p data-testid="no-recs">{t('alert.noRecs')}</p>}
      {recsState.status === 'error' && (
        <p role="alert">{t('error.detail', { message: recsState.message })}</p>
      )}
      {recsState.status === 'ready' && (
        <div className={styles.recs} data-testid="recommendations">
          <Phase title={t('alert.before')} items={localizedActions(recsState.recs, 'before', lang)} />
          <Phase title={t('alert.during')} items={localizedActions(recsState.recs, 'during', lang)} />
          <Phase title={t('alert.after')} items={localizedActions(recsState.recs, 'after', lang)} />
          <p className={styles.muted}>{t('alert.recsSource', { source: recsState.recs.source })}</p>
        </div>
      )}
    </article>
  )
}
