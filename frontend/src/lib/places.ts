import type { Location } from '../types/api'

/**
 * Saved places live ONLY in this browser (localStorage). They are personal and different
 * from the backend table `locations`, which is a shared cache of resolved places.
 */
export interface SavedPlace {
  /** Stable id: `<country>:<lat 2dp>:<lon 2dp>`, built from the stored (3 dp) coordinates. */
  id: string
  name: string
  region: string | null
  country_code: string
  lat: number
  lon: number
  saved_at: string
}

export const PLACES_KEY = 'hauntcast.places'
export const PLACES_LIMIT = 10

const ID_PATTERN = /^[A-Z]{2}:-?\d{1,3}\.\d{2}:-?\d{1,3}\.\d{2}$/

function round(value: number, decimals: number): number {
  const factor = 10 ** decimals
  const rounded = Math.round(value * factor) / factor
  return Object.is(rounded, -0) ? 0 : rounded
}

/** Coordinates are kept at about 100 m: enough for a risk query, no exact home position. */
export function roundCoordinate(value: number): number {
  return round(value, 3)
}

export function placeId(countryCode: string, lat: number, lon: number): string {
  const cc = countryCode.toUpperCase()
  return `${cc}:${round(roundCoordinate(lat), 2).toFixed(2)}:${round(roundCoordinate(lon), 2).toFixed(2)}`
}

/** The place a risk answer is about (name from the resolved location, coordinates of the query). */
export function placeFromLocation(location: Location, now: Date = new Date()): SavedPlace {
  const lat = roundCoordinate(location.lat)
  const lon = roundCoordinate(location.lon)
  const name = location.city ?? location.region ?? `${lat.toFixed(2)}, ${lon.toFixed(2)}`
  return {
    id: placeId(location.country_code, lat, lon),
    name,
    region: location.region,
    country_code: location.country_code.toUpperCase(),
    lat,
    lon,
    saved_at: now.toISOString(),
  }
}

function isPlace(value: unknown): value is SavedPlace {
  if (typeof value !== 'object' || value === null) return false
  const p = value as Record<string, unknown>
  return (
    typeof p.id === 'string' &&
    ID_PATTERN.test(p.id) &&
    typeof p.name === 'string' &&
    p.name.trim() !== '' &&
    (p.region === null || typeof p.region === 'string') &&
    typeof p.country_code === 'string' &&
    /^[A-Z]{2}$/.test(p.country_code) &&
    typeof p.lat === 'number' &&
    Number.isFinite(p.lat) &&
    Math.abs(p.lat) <= 90 &&
    typeof p.lon === 'number' &&
    Number.isFinite(p.lon) &&
    Math.abs(p.lon) <= 180 &&
    typeof p.saved_at === 'string'
  )
}

/** Reads the saved list; anything damaged or duplicated is dropped instead of crashing the app. */
export function loadPlaces(): SavedPlace[] {
  try {
    const raw = window.localStorage.getItem(PLACES_KEY)
    if (!raw) return []
    const parsed: unknown = JSON.parse(raw)
    if (!Array.isArray(parsed)) return []
    const seen = new Set<string>()
    const places: SavedPlace[] = []
    for (const item of parsed) {
      if (!isPlace(item) || seen.has(item.id)) continue
      seen.add(item.id)
      places.push(item)
      if (places.length === PLACES_LIMIT) break
    }
    return places
  } catch {
    return []
  }
}

export function persistPlaces(places: SavedPlace[]): void {
  try {
    window.localStorage.setItem(PLACES_KEY, JSON.stringify(places))
  } catch {
    // Storage blocked or full: the list lives for this visit only.
  }
}

export type AddResult =
  | { places: SavedPlace[]; added: true }
  | { places: SavedPlace[]; added: false; reason: 'duplicate' | 'limit' }

/** Pure: no duplicates (same id) and at most PLACES_LIMIT places. */
export function addPlace(places: SavedPlace[], place: SavedPlace): AddResult {
  if (places.some((p) => p.id === place.id)) return { places, added: false, reason: 'duplicate' }
  if (places.length >= PLACES_LIMIT) return { places, added: false, reason: 'limit' }
  return { places: [...places, place], added: true }
}

export function removePlace(places: SavedPlace[], id: string): SavedPlace[] {
  return places.filter((p) => p.id !== id)
}