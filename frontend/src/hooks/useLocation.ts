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

export type LocationOrigin = 'gps' | 'search'
export type PositionError = 'denied' | 'unavailable' | 'timeout'

export interface UseLocationResult {
  coords: Coords | null
  /** Where the coordinates come from: device position or a searched city. */
  origin: LocationOrigin
  /** Device accuracy radius in meters, only for `gps` and only when the browser reports it. */
  accuracyM: number | null
  /** True when GPS is denied, unsupported or failing: the UI offers city search. */
  permissionDenied: boolean
  loading: boolean
  /** Use a city picked from the search instead of the GPS position. */
  selectManual: (coords: Coords) => void
  /**
   * Ask the browser for a NEW position (never a stored one) and make it the
   * current location. Also used to go back from a searched city.
   */
  requestFreshPosition: () => void
  refreshing: boolean
  /** Why the last fresh-position request failed; null otherwise. */
  refreshError: PositionError | null
  /** Increments on every user-requested fresh position, so the risk is re-queried with refresh. */
  refreshNonce: number
  isManual: boolean
}

function errorKind(error: GeolocationPositionError): PositionError {
  if (error.code === 1) return 'denied'
  if (error.code === 3) return 'timeout'
  return 'unavailable'
}

export function useLocation(): UseLocationResult {
  const supported = typeof navigator !== 'undefined' && 'geolocation' in navigator
  const [gpsCoords, setGpsCoords] = useState<Coords | null>(null)
  const [accuracyM, setAccuracyM] = useState<number | null>(null)
  const [manual, setManual] = useState<Coords | null>(null)
  const [denied, setDenied] = useState(!supported)
  const [loading, setLoading] = useState(supported)
  const [refreshing, setRefreshing] = useState(false)
  const [refreshError, setRefreshError] = useState<PositionError | null>(null)
  const [refreshNonce, setRefreshNonce] = useState(0)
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
          setAccuracyM(Number.isFinite(position.coords.accuracy) ? position.coords.accuracy : null)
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

  const selectManual = useCallback((coords: Coords) => {
    setManual(coords)
    setRefreshError(null)
  }, [])

  const requestFreshPosition = useCallback(() => {
    if (!supported) {
      setRefreshError('unavailable')
      return
    }
    setRefreshing(true)
    setRefreshError(null)
    navigator.geolocation.getCurrentPosition(
      (position) => {
        const next = { lat: position.coords.latitude, lon: position.coords.longitude }
        last.current = { ...next, at: Date.now() }
        setGpsCoords(next)
        setAccuracyM(Number.isFinite(position.coords.accuracy) ? position.coords.accuracy : null)
        setManual(null)
        setDenied(false)
        setLoading(false)
        setRefreshing(false)
        setRefreshNonce((n) => n + 1)
      },
      (error) => {
        setRefreshing(false)
        setRefreshError(errorKind(error))
      },
      // maximumAge 0: never accept a cached position.
      { enableHighAccuracy: true, maximumAge: 0, timeout: 15_000 },
    )
  }, [supported])

  return {
    coords: manual ?? gpsCoords,
    origin: manual ? 'search' : 'gps',
    accuracyM: manual ? null : accuracyM,
    permissionDenied: denied,
    loading: manual ? false : loading,
    selectManual,
    requestFreshPosition,
    refreshing,
    refreshError,
    refreshNonce,
    isManual: manual !== null,
  }
}