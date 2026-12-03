import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, fetchRisk } from '../api/client'
import { haversineKm } from '../lib/geo'
import { saveRisk } from '../lib/riskStore'
import type { Level, RiskResponse } from '../types/api'
import type { Coords } from './useLocation'
import { TIME_THRESHOLD_MS } from './useLocation'

/** A rise only counts when both answers describe roughly the same area. */
const SAME_AREA_KM = 50

export interface UseRiskResult {
  data: RiskResponse | null
  loading: boolean
  /** Human-readable error. Never turned into "level 0": the UI shows an error state. */
  error: string | null
  lastFetched: Date | null
  /** Set when overall_level went up since the previous answer for the same area. */
  risenTo: Level | null
  dismissRise: () => void
  retry: () => void
}

export function describeError(err: unknown): string {
  if (err instanceof ApiError) {
    return err.status === 0 ? err.message : `${err.status} ${err.message}`
  }
  return err instanceof Error ? err.message : 'Unknown error'
}

export function useRisk(coords: Coords | null, refreshNonce = 0): UseRiskResult {
  const [data, setData] = useState<RiskResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [lastFetched, setLastFetched] = useState<Date | null>(null)
  const [risenTo, setRisenTo] = useState<Level | null>(null)

  const previous = useRef<RiskResponse | null>(null)
  const lastFetchAt = useRef(0)
  // Only the newest request may write state; older answers are ignored.
  const requestId = useRef(0)
  const coordsRef = useRef<Coords | null>(coords)
  // Mirror the latest coords for timers and event handlers (updated after render).
  useEffect(() => {
    coordsRef.current = coords
  }, [coords])

  const load = useCallback(async (target: Coords, refresh = false) => {
    const id = ++requestId.current
    setLoading(true)
    setError(null)
    try {
      const result = await fetchRisk(target.lat, target.lon, { refresh })
      if (id !== requestId.current) return

      const prev = previous.current
      if (
        prev &&
        result.overall_level > prev.overall_level &&
        haversineKm(prev.location.lat, prev.location.lon, result.location.lat, result.location.lon) <
          SAME_AREA_KM
      ) {
        setRisenTo(result.overall_level)
      }

      previous.current = result
      lastFetchAt.current = Date.now()
      saveRisk(result)
      setData(result)
      setLastFetched(new Date())
    } catch (err) {
      if (id !== requestId.current) return
      setData(null)
      setError(describeError(err))
    } finally {
      if (id === requestId.current) setLoading(false)
    }
  }, [])

  // Fetch whenever the (already debounced) position changes. A new nonce means the
  // user asked for a fresh position: bypass the server caches too.
  const handledNonce = useRef(refreshNonce)
  useEffect(() => {
    if (!coords) return
    const refresh = refreshNonce !== handledNonce.current
    handledNonce.current = refreshNonce
    void load(coords, refresh)
  }, [coords, refreshNonce, load])

  // Re-fetch when the tab becomes visible again after 10+ minutes.
  useEffect(() => {
    const onVisible = () => {
      if (document.visibilityState !== 'visible') return
      const target = coordsRef.current
      if (target && Date.now() - lastFetchAt.current >= TIME_THRESHOLD_MS) void load(target)
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => document.removeEventListener('visibilitychange', onVisible)
  }, [load])

  // Poll every 10 minutes while the app stays open.
  useEffect(() => {
    const timer = window.setInterval(() => {
      const target = coordsRef.current
      if (target && document.visibilityState === 'visible') void load(target)
    }, TIME_THRESHOLD_MS)
    return () => window.clearInterval(timer)
  }, [load])

  const retry = useCallback(() => {
    if (coordsRef.current) void load(coordsRef.current, true)
  }, [load])

  const dismissRise = useCallback(() => setRisenTo(null), [])

  return { data, loading, error, lastFetched, risenTo, dismissRise, retry }
}
