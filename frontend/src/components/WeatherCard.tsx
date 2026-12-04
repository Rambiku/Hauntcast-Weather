import type { ReactNode } from 'react'
import { useTranslation } from '../hooks/useTranslation'
import { formatRelative } from '../lib/time'
import { formatTemp, weatherCodeKey } from '../lib/weather'
import type { CurrentWeather } from '../types/api'
import { WeatherGlyph } from './WeatherGlyph'
import styles from './WeatherCard.module.css'

function fmt(n: number | null): string | null {
  return n !== null && Number.isFinite(n) ? String(Math.round(n)) : null
}

/** Line icons for the fact tiles (24×24, drawn with the current color). */
const TILE_ICON = {
  feels: 'M10 4a2 2 0 0 1 4 0v9.5a4 4 0 1 1-4 0z M12 9v6',
  max: 'M12 19V5 M6 11l6-6 6 6',
  min: 'M12 5v14 M6 13l6 6 6-6',
  wind: 'M3 8h10a3 3 0 1 0-3-3 M3 12h15a3 3 0 1 1-3 3 M3 16h7',
  humidity: 'M12 3.5s6 6.8 6 10.5a6 6 0 0 1-12 0c0-3.7 6-10.5 6-10.5z',
} as const

interface TileProps {
  icon: keyof typeof TILE_ICON
  label: string
  children: ReactNode
}

function Tile({ icon, label, children }: TileProps) {
  return (
    <div className={styles.tile}>
      <svg className={styles.tileIcon} viewBox="0 0 24 24" aria-hidden="true">
        <path d={TILE_ICON[icon]} />
      </svg>
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  )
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
  const humidity = fmt(weather.relative_humidity_pct)

  return (
    <section className={styles.card} aria-labelledby="weather-title" data-testid="weather-card">
      <h2 id="weather-title" className={styles.title}>
        {t('weather.title')}
      </h2>

      <div className={styles.hero}>
        <span className={styles.glyph}>
          <WeatherGlyph code={weather.weather_code} isDay={weather.is_day} />
        </span>
        <p className={styles.temp} data-testid="weather-temp">
          {temp ?? '—'}
        </p>
        <p className={styles.condition} data-testid="weather-condition">
          {condKey ? t(condKey) : t('weather.unknownCondition')}
        </p>
      </div>

      <dl className={styles.tiles}>
        {feels && (
          <Tile icon="feels" label={t('weather.tile.feels')}>
            {feels}
          </Tile>
        )}
        {max && (
          <Tile icon="max" label={t('weather.tile.max')}>
            {max}
          </Tile>
        )}
        {min && (
          <Tile icon="min" label={t('weather.tile.min')}>
            {min}
          </Tile>
        )}
        {wind && (
          <Tile icon="wind" label={t('weather.tile.wind')}>
            {t('weather.kmh', { speed: wind })}
            {gusts && <span className={styles.sub}>{t('weather.gusts', { gusts })}</span>}
          </Tile>
        )}
        {humidity && (
          <Tile icon="humidity" label={t('weather.tile.humidity')}>
            {humidity} %
          </Tile>
        )}
      </dl>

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
