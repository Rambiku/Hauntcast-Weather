import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { useLocation as useRouterLocation, useNavigate } from 'react-router-dom'
import { usePlaceNotices } from '../hooks/usePlaceNotices'
import { usePlaceWatcher } from '../hooks/usePlaceWatcher'
import { useSavedPlaces } from '../hooks/useSavedPlaces'
import { demoParams } from '../lib/demo'
import { recordReading } from '../lib/placeLevels'
import { placeFromLocation } from '../lib/places'
import { PlacesContext, type DashboardReport, type PlacesContextValue } from './places'

/**
 * Saved places, their monitoring and the "risk rose" notices, for the WHOLE app.
 *
 * It is mounted above the routes, so the watcher keeps running and notices keep appearing on
 * the dashboard, the alert detail and /scenes. On the dashboard the answer the screen already
 * loaded is reused for the place it shows; on the other routes that place is monitored like
 * any other saved place.
 */
export function PlacesProvider({ children }: { children: ReactNode }) {
  const saved = useSavedPlaces()
  const { notices, dismiss } = usePlaceNotices()
  const navigate = useNavigate()
  const { search } = useRouterLocation()
  // Router search (also under MemoryRouter in tests) or the real address bar.
  const demo = demoParams(search) !== null || demoParams() !== null

  const [dashboard, setDashboard] = useState<DashboardReport | null>(null)
  // One map for the life of the app: when each saved place was last read (dashboard or watcher).
  const [lastChecked] = useState(() => new Map<string, number>())

  const reportDashboard = useCallback((report: DashboardReport | null) => {
    setDashboard((prev) =>
      prev === report || (prev && report && prev.risk === report.risk && prev.settled === report.settled)
        ? prev
        : report,
    )
  }, [])

  const dashboardPlaceId = useMemo(
    () => (dashboard?.risk ? placeFromLocation(dashboard.risk.location).id : null),
    [dashboard],
  )

  // The dashboard's answer judges the place it shows (also right after the user saves it).
  useEffect(() => {
    const risk = dashboard?.risk
    if (!risk || demo || dashboardPlaceId === null) return
    const place = saved.places.find((p) => p.id === dashboardPlaceId)
    if (!place) return
    lastChecked.set(place.id, Date.now())
    recordReading(place, risk)
  }, [dashboard, dashboardPlaceId, demo, saved.places, lastChecked])

  // Wait for the dashboard's own first answer so its place is never queried twice at start.
  usePlaceWatcher({
    places: saved.places,
    excludeId: dashboard ? dashboardPlaceId : null,
    enabled: !demo && (dashboard === null || dashboard.settled),
    lastChecked,
  })

  const openPlace = useCallback(
    (placeId: string) => navigate({ pathname: '/', search: `?place=${encodeURIComponent(placeId)}` }),
    [navigate],
  )

  const value = useMemo<PlacesContextValue>(
    () => ({ saved, notices, dismissNotice: dismiss, openPlace, reportDashboard, demo }),
    [saved, notices, dismiss, openPlace, reportDashboard, demo],
  )

  return <PlacesContext.Provider value={value}>{children}</PlacesContext.Provider>
}
