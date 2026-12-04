import { useEffect } from 'react'
import { Link } from 'react-router-dom'
import { useLocation } from '../hooks/useLocation'
import { useRisk } from '../hooks/useRisk'
import { useTranslation } from '../hooks/useTranslation'
import { AlertCard } from '../components/AlertCard'
import { CitySearch } from '../components/CitySearch'
import { ErrorState } from '../components/ErrorState'
import { LoadingSpinner } from '../components/LoadingSpinner'
import { RiskBadge } from '../components/RiskBadge'
import { LocationBar } from '../components/LocationBar'
import { PriorityAlertCard } from '../components/PriorityAlertCard'
import { SourceWarning } from '../components/SourceWarning'
import { WeatherCard } from '../components/WeatherCard'
import type { Lang } from '../context/language'
import { pickTopAlert } from '../lib/alerts'
import { hazardName } from '../lib/alertInfo'
import { deriveAtmosphere, setAtmosphere } from '../lib/atmosphere'
import { demoParams } from '../lib/demo'
import { countryName } from '../lib/country'
import type { Location, RiskResponse } from '../types/api'
import styles from './MainScreen.module.css'

const DEMO_COORDS = { lat: -16.409, lon: -71.537 }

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
  // Demo mode does not need the user's position: it shows a simulated alert.
  const demo = demoParams() !== null
  const coords = loc.coords ?? (demo ? DEMO_COORDS : null)
  const risk = useRisk(coords, loc.refreshNonce)

  const data = risk.data

  // The background follows the featured alert (or the real weather).
  useEffect(() => {
    if (data) setAtmosphere(deriveAtmosphere(data))
  }, [data])

  const search = (
    <CitySearch
      explain={loc.permissionDenied && !loc.coords}
      onSelect={(r) => loc.selectManual({ lat: r.lat, lon: r.lon })}
    />
  )

  let body
  if (!coords) {
    body = loc.loading ? <LoadingSpinner label={t('locating')} /> : search
  } else if (risk.error) {
    // Never display a level when the request failed: show the error instead.
    body = <ErrorState message={risk.error} onRetry={risk.retry} />
  } else if (!data) {
    body = <LoadingSpinner label={t('loading')} />
  } else {
    const allOk = data.sources_status.every((s) => s.ok)
    const calm = data.overall_level === 0 && data.alerts.length === 0 && allOk

    const top = pickTopAlert(data.alerts)
    const others = data.alerts.slice(1)

    const priority = top && (
      <PriorityAlertCard
        alert={top}
        country={data.location.country_code}
        recommendations={data.recommendations[top.hazard]}
      />
    )

    body = (
      // Wide screens: a dashboard (weather beside the risk level, then the
      // featured alert across the full width). Phones: one column, same order.
      <div className={styles.dashboard}>
        <div className={styles.full}>
          <LocationBar
            name={locationName(data.location, lang)}
            origin={loc.origin}
            accuracyM={loc.accuracyM}
            refreshing={loc.refreshing}
            refreshError={loc.refreshError}
            onUpdate={loc.requestFreshPosition}
          />
        </div>

        <div className={styles.weather}>
          <WeatherCard weather={data.current_weather} />
        </div>

        {/* The risk card names the main hazard and lists the other possible ones with their level. */}
        <div className={styles.risk}>
          <RiskBadge
            level={data.overall_level}
            hazard={top ? { slug: top.hazard, name: hazardName(top, t) } : undefined}
          >
            {others.length > 0 && (
              <section className={styles.others} aria-labelledby="alerts-title">
                <h3 id="alerts-title" className={styles.othersTitle}>
                  {t('risk.others')}
                </h3>
                <div className={styles.otherList}>
                  {others.map((alert) => (
                    <AlertCard key={alert.id} alert={alert} country={data.location.country_code} compact />
                  ))}
                </div>
              </section>
            )}
          </RiskBadge>
        </div>

        {/* At danger levels the actions come before any illustration. */}
        {data.overall_level >= 3 && (
          <div className={styles.full}>
            <WhatToDoNow risk={data} />
          </div>
        )}

        {priority && <div className={styles.full}>{priority}</div>}

        {data.alerts.length === 0 && !allOk && (
          <section className={`${styles.full} ${styles.insufficient}`} data-testid="insufficient-state">
            <h2>{t('insufficient.title')}</h2>
            <p>{t('insufficient.body')}</p>
          </section>
        )}

        <div className={styles.full}>
          <SourceWarning sources={data.sources_status} />
        </div>

        {calm && (
          <section className={`${styles.full} ${styles.calm}`} data-testid="calm-state">
            <h2>{t('calm.title')}</h2>
            <p>{t('calm.body')}</p>
          </section>
        )}

        {data.emergency_numbers.length > 0 && (
          <section className={`${styles.full} ${styles.panel}`} aria-labelledby="emergency-title">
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
      </div>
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

      <footer className={styles.footer}>
        {coords && (
          <details className={styles.change}>
            <summary>{t('search.title')}</summary>
            {search}
          </details>
        )}
        <Link to="/scenes" className={styles.scenesLink}>
          {t('scenes.link')} →
        </Link>
      </footer>
    </div>
  )
}
