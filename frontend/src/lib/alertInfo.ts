import type { TranslateFn } from '../hooks/useTranslation'
import type { Lang } from '../context/language'
import type { HazardAlert } from '../types/api'
import { isSimulated } from './demo'
import { formatDateTime } from './time'

/**
 * Display name of an alert's phenomenon. Estimated `ola_calor` alerts are
 * "High temperatures": we never claim a heat wave from a forecast threshold.
 */
export function hazardName(alert: HazardAlert, t: TranslateFn): string {
  if (alert.hazard === 'ola_calor' && alert.kind === 'estimated') {
    return t('hazard.ola_calor.estimated')
  }
  return t(`hazard.${alert.hazard}`)
}

/** "Official", "Estimated" or "Simulated": what kind of alert this is, in words. */
export function kindLabel(alert: HazardAlert, t: TranslateFn): string {
  if (isSimulated(alert)) return t('alert.simulated')
  return alert.kind === 'official' ? t('alert.official') : t('alert.estimated')
}

/** Source shown to the user; a simulation is never attributed to a real service. */
export function sourceName(alert: HazardAlert, t: TranslateFn): string {
  return isSimulated(alert) ? t('source.demo') : alert.source
}

/**
 * Headline of an alert. Demo alerts carry a fixed bilingual headline in the data;
 * the interface shows the one in the active language instead.
 */
export function alertTitle(alert: HazardAlert, t: TranslateFn): string {
  return isSimulated(alert) ? t('demo.alert.title') : alert.title
}

export function alertDescription(alert: HazardAlert, t: TranslateFn): string {
  return isSimulated(alert) ? t('demo.alert.description') : alert.description
}

function formatRange(startIso: string, endIso: string, lang: Lang, t: TranslateFn): string {
  return t('period.range', {
    start: formatDateTime(startIso, lang),
    end: formatDateTime(endIso, lang),
  })
}

/**
 * Period text. `starts_at`/`ends_at` come from the source (or the model run);
 * when both are unknown we say so instead of showing the query time.
 */
export function periodText(alert: HazardAlert, lang: Lang, t: TranslateFn): string {
  if (isSimulated(alert)) return t('period.simulated')
  const { starts_at: start, ends_at: end } = alert
  if (alert.hazard === 'sismo' && start) {
    return t('period.occurred', { time: formatDateTime(start, lang) })
  }
  if (start && end) return formatRange(start, end, lang, t)
  if (start) return t('period.from', { start: formatDateTime(start, lang) })
  if (end) return t('period.until', { end: formatDateTime(end, lang) })
  return t('period.unknown')
}

export function peakText(alert: HazardAlert, lang: Lang, t: TranslateFn): string | null {
  const { peak_starts_at: start, peak_ends_at: end } = alert
  if (!start || !end) return null
  return t('period.peak', { range: formatRange(start, end, lang, t) })
}

export function issuedText(alert: HazardAlert, lang: Lang, t: TranslateFn): string | null {
  // A simulation was not issued by anybody.
  if (isSimulated(alert) || !alert.issued_at) return null
  const date = new Date(alert.issued_at)
  if (Number.isNaN(date.getTime())) return null
  // A date-only source must not show an invented clock time.
  const text =
    alert.issued_precision === 'date'
      ? date.toLocaleDateString(lang, { dateStyle: 'medium', timeZone: 'UTC' })
      : formatDateTime(alert.issued_at, lang)
  return t('period.issued', { date: text })
}

/** Probability only when the source supplied a usable value. */
export function probabilityText(alert: HazardAlert, t: TranslateFn): string {
  const p = alert.probability_percent
  if (typeof p === 'number' && Number.isFinite(p) && p >= 0 && p <= 100) {
    return t('probability.value', { pct: Math.round(p) })
  }
  return t('probability.na')
}

function kmText(km: number): string {
  return km < 10 ? km.toFixed(1) : String(Math.round(km))
}

/** What the alert covers. Regional events are never presented as "at your location". */
export function scopeText(alert: HazardAlert, t: TranslateFn): string | null {
  if (isSimulated(alert)) return null
  switch (alert.scope) {
    case 'point':
      return t('scope.point')
    case 'area':
      return t('scope.area', { km: Math.round(alert.resolution_km ?? 11) })
    case 'municipality':
      return alert.distance_km === null
        ? null
        : t('scope.municipality', { km: kmText(alert.distance_km) })
    case 'regional':
      if (alert.distance_km === null) return t('scope.regional.unknown')
      if (alert.distance_km < 1) return t('scope.regional.near')
      return t('scope.regional', { km: kmText(alert.distance_km) })
    default:
      return null
  }
}
