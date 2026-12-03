import { useCallback, useEffect, useRef, useState } from 'react'
import { haversineKm } from '../lib/geo'

export const DISTANCE_THRESHOLD_KM = 1.0
export const TIME_THRESHOLD_MS = 10 * 60 * 1000

export interface Coords {
  lat: number
  lon: number
}

interface LastEmitted extends Coords {
  at: number
}

/**
 * Decide whether a new GPS fix should replace the last one we reported.
 * The risk endpoint is expensive, so we only react to real movement (> 1 km)
 * or when 10 minutes have passed.
 */
export function shouldEmit(prev: LastEmitted | null, next: Coords, now: number): boolean {
  if (prev === null) return true
  if (now - prev.at >= TIME_THRESHOLD_MS) return true
  return haversineKm(prev.lat, prev.lon, next.lat, next.lon) > DISTANCE_THRESHOLD_KM
}

export interface UseLocationResult {
  coords: Coords | null
  /** True when GPS is denied, unsupported or failing: the UI offers city search. */
  permissionDenied: boolean
  loading: boolean
  /** Use a city picked from the search instead of the GPS position. */
  selectManual: (coords: Coords) => void
  /** Go back to following the GPS position. */
  useGps: () => void
  isManual: boolean
}

export function useLocation(): UseLocationResult {
  const supported = typeof navigator !== 'undefined' && 'geolocation' in navigator
  const [gpsCoords, setGpsCoords] = useState<Coords | null>(null)
  const [manual, setManual] = useState<Coords | null>(null)
  const [denied, setDenied] = useState(!supported)
  const [loading, setLoading] = useState(supported)
  const last = useRef<LastEmitted | null>(null)

  useEffect(() => {
    if (!supported) return

    // Keep a reference: cleanup must talk to the same object that registered the watcher.
    const geo = navigator.geolocation
    const watchId = geo.watchPosition(
      (position) => {
        const next = { lat: position.coords.latitude, lon: position.coords.longitude }
        const now = Date.now()
        setDenied(false)
        setLoading(false)
        if (shouldEmit(last.current, next, now)) {
          last.current = { ...next, at: now }
          setGpsCoords(next)
        }
      },
      () => {
        // Denied, unavailable or timed out: stop waiting and offer city search.
        setDenied(true)
        setLoading(false)
      },
      { enableHighAccuracy: false, maximumAge: 60_000, timeout: 15_000 },
    )

    return () => geo.clearWatch(watchId)
  }, [supported])

  const selectManual = useCallback((coords: Coords) => setManual(coords), [])
  const useGps = useCallback(() => setManual(null), [])

  return {
    coords: manual ?? gpsCoords,
    permissionDenied: denied,
    loading: manual ? false : loading,
    selectManual,
    useGps,
    isManual: manual !== null,
  }
}
