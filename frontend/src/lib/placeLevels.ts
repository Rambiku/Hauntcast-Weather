import type { HazardAlert, Level, RiskResponse } from '../types/api'
import { isSimulated } from './demo'
import type { SavedPlace } from './places'

/*
 * "Did the risk of a saved place go up?"  The rule is the same one the backend uses to send
 * Web Push (services/notification_service.py) and both read tests/fixtures/place_level_cases.json.
 *
 * reference = last VALID level of the place. A reading is complete when the request worked,
 * at least one provider answered and every provider answered ok (recommendations and
 * emergency_numbers are auxiliary lookups and do not count). A degraded reading never uses
 * overall_level (the engine raises it to 2 when a source failed and nothing was found); it only
 * counts through the level of its real alerts and can only RAISE the reference.
 */
export type ReadingAction = 'establish' | 'rise' | 'lower' | 'keep' | 'ignore'

export interface Reading {
  ok: boolean
  overall_level?: unknown
  alert_levels?: unknown[]
  sources?: Record<string, boolean>
  simulated?: boolean
}

export interface Decision {
  action: ReadingAction
  referenceAfter: Level | null
}

const AUXILIARY_SOURCES = new Set(['recommendations', 'emergency_numbers'])

export function isLevel(value: unknown): value is Level {
  return typeof value === 'number' && Number.isInteger(value) && value >= 0 && value <= 4
}

export function evaluateReading(reference: Level | null, reading: Reading): Decision {
  const unchanged: Decision = { action: 'ignore', referenceAfter: reference }
  if (!reading.ok || reading.simulated) return unchanged

  const providers = Object.entries(reading.sources ?? {}).filter(([name]) => !AUXILIARY_SOURCES.has(name))
  const complete = providers.length > 0 && providers.every(([, ok]) => ok === true)

  let value: Level
  if (complete) {
    if (!isLevel(reading.overall_level)) return unchanged
    value = reading.overall_level
  } else {
    // Only real alerts count; invalid levels are skipped.
    value = (reading.alert_levels ?? []).filter(isLevel).reduce<Level>((max, l) => (l > max ? l : max), 0)
  }

  if (reference === null) {
    return complete ? { action: 'establish', referenceAfter: value } : unchanged
  }
  if (value > reference) return { action: 'rise', referenceAfter: value }
  if (complete && value < reference) return { action: 'lower', referenceAfter: value }
  return { action: 'keep', referenceAfter: reference }
}

/** Compact description of a risk response, as the rule needs it. */
export function readingFromRisk(risk: RiskResponse): Reading {
  const sources: Record<string, boolean> = {}
  for (const s of risk.sources_status) sources[s.source] = s.ok === true
  return {
    ok: true,
    overall_level: risk.overall_level,
    alert_levels: risk.alerts.map((a) => a.level),
    sources,
    simulated: risk.alerts.some(isSimulated),
  }
}

// ---------------------------------------------------------------------------
// Persistence: reference per place and the notices shown inside the app
// ---------------------------------------------------------------------------
export const LEVELS_KEY = 'hauntcast.placeLevels'
export const NOTICES_KEY = 'hauntcast.placeNotices'
export const NOTICES_EVENT = 'hauntcast:place-notices'
export const LEVELS_EVENT = 'hauntcast:place-levels'
const MAX_NOTICES = 20
/** A second notice for the same place and the same jump inside this window is the same rise. */
export const NOTICE_DEBOUNCE_MS = 10 * 60 * 1000

interface StoredLevel {
  level: Level
  at: string
}

export interface PlaceNotice {
  id: string
  place_id: string
  place_name: string
  country_code: string
  from: Level
  to: Level
  at: string
  /** The featured alert of the reading that confirmed the rise (opens the existing detail). */
  alert: HazardAlert | null
  seen: boolean
}

function readJson<T>(key: string, fallback: T): T {
  try {
    const raw = window.localStorage.getItem(key)
    return raw ? (JSON.parse(raw) as T) : fallback
  } catch {
    return fallback
  }
}

function writeJson(key: string, value: unknown): void {
  try {
    window.localStorage.setItem(key, JSON.stringify(value))
  } catch {
    // Storage blocked or full: references live for this visit only.
  }
}

function levels(): Record<string, StoredLevel> {
  const data = readJson<Record<string, StoredLevel>>(LEVELS_KEY, {})
  return typeof data === 'object' && data !== null && !Array.isArray(data) ? data : {}
}

export function getReference(placeId: string): Level | null {
  const entry = levels()[placeId]
  return entry && isLevel(entry.level) ? entry.level : null
}

function setReference(placeId: string, level: Level, now: Date): void {
  writeJson(LEVELS_KEY, { ...levels(), [placeId]: { level, at: now.toISOString() } })
  window.dispatchEvent(new Event(LEVELS_EVENT))
}

export function loadNotices(): PlaceNotice[] {
  const data = readJson<PlaceNotice[]>(NOTICES_KEY, [])
  return Array.isArray(data) ? data.filter((n) => n && typeof n.id === 'string' && isLevel(n.from) && isLevel(n.to)) : []
}

function saveNotices(notices: PlaceNotice[]): void {
  writeJson(NOTICES_KEY, notices.slice(-MAX_NOTICES))
  window.dispatchEvent(new Event(NOTICES_EVENT))
}

export function dismissNotice(id: string): void {
  saveNotices(loadNotices().map((n) => (n.id === id ? { ...n, seen: true } : n)))
}

/** The alert of a notice (the detail screen finds it here after a reload). */
export function findNoticeAlert(alertId: string): { alert: HazardAlert; country: string } | null {
  for (const n of loadNotices()) {
    if (n.alert && n.alert.id === alertId) return { alert: n.alert, country: n.country_code }
  }
  return null
}

/** A removed place leaves no reference and no notices behind. */
export function forgetPlace(placeId: string): void {
  const rest = { ...levels() }
  delete rest[placeId]
  writeJson(LEVELS_KEY, rest)
  window.dispatchEvent(new Event(LEVELS_EVENT))
  saveNotices(loadNotices().filter((n) => n.place_id !== placeId))
}

/**
 * Judge one reading of a saved place. `risk` is null when the query failed. The reference is
 * written BEFORE the notice is returned, so reading the same answer again is `keep`: one
 * notice per confirmed rise. Returns the new notice, or null.
 */
export function recordReading(
  place: SavedPlace,
  risk: RiskResponse | null,
  now: Date = new Date(),
): PlaceNotice | null {
  const reference = getReference(place.id)
  const decision = evaluateReading(reference, risk ? readingFromRisk(risk) : { ok: false })

  if (decision.referenceAfter !== null && decision.referenceAfter !== reference) {
    setReference(place.id, decision.referenceAfter, now)
  }
  if (decision.action !== 'rise' || reference === null || decision.referenceAfter === null) return null

  const to = decision.referenceAfter
  const id = `${place.id}:${reference}>${to}`
  const recent = loadNotices().find(
    (n) => n.id.startsWith(`${id}:`) && now.getTime() - Date.parse(n.at) < NOTICE_DEBOUNCE_MS,
  )
  if (recent) return null

  const notice: PlaceNotice = {
    id: `${id}:${now.getTime()}`,
    place_id: place.id,
    place_name: place.name,
    country_code: place.country_code,
    from: reference,
    to,
    at: now.toISOString(),
    alert: risk?.alerts[0] ?? null,
    seen: false,
  }
  saveNotices([...loadNotices(), notice])
  return notice
}