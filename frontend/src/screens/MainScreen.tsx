import { useLocation } from '../hooks/useLocation'
import { useRisk } from '../hooks/useRisk'
import { useTranslation } from '../hooks/useTranslation'
import { AlertCard } from '../components/AlertCard'
import { CitySearch } from '../components/CitySearch'
import { ErrorState } from '../components/ErrorState'
import { LoadingSpinner } from '../components/LoadingSpinner'
import { RiskBadge } from '../components/RiskBadge'
import { SourceWarning } from '../components/SourceWarning'
import type { Lang } from '../context/language'
import { pickTopAlert } from '../lib/alerts'
import { countryName } from '../lib/country'
import { formatRelative } from '../lib/time'
import type { Location, RiskResponse } from '../types/api'
import styles from './MainScreen.module.css'

function locationName(location: Location, lang: Lang): string {
  const place = location.city ?? location.region
  const label = place ?? `${location.lat.toFixed(2)}, ${location.lon.toFixed(2)}`
  return `${label}, ${countryName(location.country_code, lang)}`
}

function WhatToDoNow({ risk }: { risk: RiskResponse }) {
  const { t } = useTranslation()
  const top = pickTopAlert(risk.alerts)
  if (!top) return null

  const during = risk.recommendations[top.hazard]?.during ?? []
  const source = risk.recommendations[top.hazard]?.source

  return (
    <section className={styles.whatToDo} aria-labelledby="what-to-do" data-testid="what-to-do">
      <h2 id="what-to-do" className={styles.whatToDoTitle}>
        {t('whatToDo')}
      </h2>
      {/* Official advice always comes first. */}
      {top.official_recommendation && (
        <p className={styles.officialAdvice}>{top.official_recommendation}</p>
      )}
      {during.length > 0 ? (
        <ul>
          {during.map((action) => (
            <li key={action}>{action}</li>
          ))}
        </ul>
      ) : (
        !top.official_recommendation && <p>{t('whatToDo.none')}</p>
      )}
      {source && during.length > 0 && (
        <p className={styles.muted}>{t('whatToDo.source', { source })}</p>
      )}
    </section>
  )
}

export function MainScreen() {
  const { t, lang } = useTranslation()
  const loc = useLocation()
  const risk = useRisk(loc.coords)

  const data = risk.data

  const search = (
    <CitySearch
      explain={loc.permissionDenied && !loc.coords}
      onSelect={(r) => loc.selectManual({ lat: r.lat, lon: r.lon })}
    />
  )

  let body
  if (!loc.coords) {
    body = loc.loading ? <LoadingSpinner label={t('locating')} /> : search
  } else if (risk.error) {
    // Never display a level when the request failed: show the error instead.
    body = <ErrorState message={risk.error} onRetry={risk.retry} />
  } else if (!data) {
    body = <LoadingSpinner label={t('loading')} />
  } else {
    const allOk = data.sources_status.every((s) => s.ok)
    const calm = data.overall_level === 0 && data.alerts.length === 0 && allOk

    body = (
      <>
        <p className={styles.location} data-testid="location-name">
          {locationName(data.location, lang)}
        </p>
        <RiskBadge level={data.overall_level} />
        <p className={styles.muted}>
          {t('updated', { time: formatRelative(data.updated_at, lang) })}
        </p>

        {data.overall_level >= 3 && <WhatToDoNow risk={data} />}

        {data.alerts.length > 0 && (
          <section aria-labelledby="alerts-title">
            <h2 id="alerts-title" className={styles.sectionTitle}>
              {t('alerts.title')}
            </h2>
            <div className={styles.alertList}>
              {data.alerts.map((alert) => (
                <AlertCard key={alert.id} alert={alert} country={data.location.country_code} />
              ))}
            </div>
          </section>
        )}

        <SourceWarning sources={data.sources_status} />

        {calm && (
          <section className={styles.calm} data-testid="calm-state">
            <h2>{t('calm.title')}</h2>
            <p>{t('calm.body')}</p>
          </section>
        )}

        {data.emergency_numbers.length > 0 && (
          <section aria-labelledby="emergency-title">
            <h2 id="emergency-title" className={styles.sectionTitle}>
              {t('emergency.title')}
            </h2>
            <ul className={styles.emergency}>
              {data.emergency_numbers.map((n) => (
                <li key={`${n.label}-${n.number}`}>
                  <span>{n.label}</span>
                  <a href={`tel:${n.number}`}>{n.number}</a>
                </li>
              ))}
            </ul>
          </section>
        )}
      </>
    )
  }

  return (
    <div className={styles.screen}>
      {risk.risenTo !== null && (
        <div className={styles.riseBanner} role="alert" data-testid="rise-banner">
          <span>⚠ {t('level.rose', { level: risk.risenTo })}</span>
          <button type="button" onClick={risk.dismissRise}>
            {t('dismiss')}
          </button>
        </div>
      )}

      {body}

      {loc.coords && (
        <details className={styles.change}>
          <summary>{t('search.title')}</summary>
          {search}
          {loc.isManual && !loc.permissionDenied && (
            <button type="button" className={styles.useGps} onClick={loc.useGps}>
              {t('search.use')}
            </button>
          )}
        </details>
      )}
    </div>
  )
}
