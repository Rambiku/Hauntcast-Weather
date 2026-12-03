import { useTranslation } from '../hooks/useTranslation'
import { formatRelative } from '../lib/time'
import { formatTemp, weatherCodeKey } from '../lib/weather'
import type { CurrentWeather } from '../types/api'
import styles from './WeatherCard.module.css'

function fmt(n: number | null): string | null {
  return n !== null && Number.isFinite(n) ? String(Math.round(n)) : null
}

export function WeatherCard({ weather }: { weather: CurrentWeather }) {
  const { t, lang } = useTranslation()

  if (weather.status !== 'ok') {
    return (
      <section className={styles.card} aria-labelledby="weather-title" data-testid="weather-unavailable">
        <h2 id="weather-title" className={styles.title}>
          {t('weather.title')}
        </h2>
        <p className={styles.muted}>{t('weather.unavailable')}</p>
      </section>
    )
  }

  const temp = formatTemp(weather.temperature_c, lang)
  const feels = formatTemp(weather.apparent_temperature_c, lang)
  const max = formatTemp(weather.temp_max_c, lang)
  const min = formatTemp(weather.temp_min_c, lang)
  const condKey = weatherCodeKey(weather.weather_code)
  const wind = fmt(weather.wind_speed_kmh)
  const gusts = fmt(weather.wind_gusts_kmh)

  return (
    <section className={styles.card} aria-labelledby="weather-title" data-testid="weather-card">
      <h2 id="weather-title" className={styles.title}>
        {t('weather.title')}
      </h2>
      <div className={styles.main}>
        <p className={styles.temp} data-testid="weather-temp">
          {temp ?? '—'}
        </p>
        <p className={styles.condition} data-testid="weather-condition">
          {condKey ? t(condKey) : t('weather.unknownCondition')}
        </p>
      </div>
      <ul className={styles.facts}>
        {feels && <li>{t('weather.feelsLike', { temp: feels })}</li>}
        {max && min && <li>{t('weather.maxmin', { max, min })}</li>}
        {wind && (
          <li>
            {t('weather.wind', { speed: wind })}
            {gusts && ` · ${t('weather.gusts', { gusts })}`}
          </li>
        )}
      </ul>
      {/* The measurement time is secondary data, never the time of a phenomenon. */}
      <p className={styles.muted}>
        {weather.observed_at && `${t('weather.observed', { time: formatRelative(weather.observed_at, lang) })} · `}
        {weather.resolution_km !== null && weather.grid_distance_km !== null
          ? t('weather.area', {
              km: Math.round(weather.resolution_km),
              dist: Math.round(weather.grid_distance_km),
            })
          : weather.source}
      </p>
    </section>
  )
}
