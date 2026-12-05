import { useCallback, useEffect, useRef } from 'react'
import { fetchRisk } from '../api/client'
import { recordReading } from '../lib/placeLevels'
import type { SavedPlace } from '../lib/places'

/** A saved place is checked at most this often while the app is open (same as the dashboard). */
export const WATCH_INTERVAL_MS = 10 * 60 * 1000
/** How often the scheduler looks for places that are due. It does not query by itself. */
export const WATCH_TICK_MS = 60 * 1000

interface Options {
  places: SavedPlace[]
  /** Place the dashboard is showing right now: the dashboard's own query covers it. */
  excludeId: string | null
  /** Off in demo mode and while the dashboard's first answer is still loading. */
  enabled: boolean
  /**
   * When each place was last read (by this watcher or by the dashboard). Shared with the
   * owner so a place read by the dashboard is not read again by the watcher right after.
   */
  lastChecked: Map<string, number>
}

/**
 * One scheduler for the whole app (mounted in the shell, so it keeps running on every route).
 *
 * * A place is due when it was never read in this session or was read 10+ minutes ago.
 * * Only one pass runs at a time and places are read one after another: navigating, a tab that
 *   becomes visible again or a new saved place never start a second, overlapping pass. A request
 *   that arrives during a pass is folded into one more pass at the end.
 * * A place is marked as read BEFORE its query, so nothing can query it twice in parallel.
 * * A failed query is recorded as such (it changes nothing; see lib/placeLevels.ts).
 */
export function usePlaceWatcher({ places, excludeId, enabled, lastChecked }: Options): void {
  const placesRef = useRef(places)
  const excludeRef = useRef(excludeId)
  const enabledRef = useRef(enabled)
  const running = useRef(false)
  const again = useRef(false)
  const alive = useRef(true)

  useEffect(() => {
    placesRef.current = places
    excludeRef.current = excludeId
    enabledRef.current = enabled
  }, [places, excludeId, enabled])

  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])

  const run = useCallback(async () => {
    if (running.current) {
      again.current = true
      return
    }
    running.current = true
    try {
      do {
        again.current = false
        for (const place of placesRef.current) {
          if (!alive.current || !enabledRef.current) return
          if (place.id === excludeRef.current) continue
          const last = lastChecked.get(place.id)
          if (last !== undefined && Date.now() - last < WATCH_INTERVAL_MS) continue
          lastChecked.set(place.id, Date.now())
          let risk = null
          try {
            risk = await fetchRisk(place.lat, place.lon)
          } catch {
            risk = null
          }
          // Removed while its query was running: forget the answer.
          if (!alive.current || !placesRef.current.some((p) => p.id === place.id)) continue
          recordReading(place, risk)
        }
      } while (again.current && alive.current && enabledRef.current)
    } finally {
      running.current = false
    }
  }, [lastChecked])

  const signature = places.map((p) => p.id).join('|')

  useEffect(() => {
    if (!enabled || signature === '') return
    // Start on the next task, not now: child screens run their effects first, so the dashboard
    // has the chance to say "I am loading this place" (which disables or narrows this watcher)
    // before anything is queried. Otherwise the visible place would be read twice at start.
    const first = window.setTimeout(() => void run(), 0)
    const timer = window.setInterval(() => void run(), WATCH_TICK_MS)
    const onVisible = () => {
      if (document.visibilityState === 'visible') void run()
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      window.clearTimeout(first)
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [enabled, signature, excludeId, run])
}
