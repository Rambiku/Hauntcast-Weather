import { createContext, useContext } from 'react'
import type { UseSavedPlacesResult } from '../hooks/useSavedPlaces'
import type { PlaceNotice } from '../lib/placeLevels'
import type { RiskResponse } from '../types/api'

/** What the dashboard tells the app shell about the place it is showing. */
export interface DashboardReport {
  /** The risk answer the dashboard already loaded (null while loading or after an error). */
  risk: RiskResponse | null
  /** False while the dashboard's own query for this place is still running. */
  settled: boolean
}

export interface PlacesContextValue {
  /** Places saved on this device (no account). */
  saved: UseSavedPlacesResult
  /** Unseen "risk rose" notices, shown on every screen. */
  notices: PlaceNotice[]
  dismissNotice: (id: string) => void
  /** Go to the dashboard and show this saved place (works from any screen). */
  openPlace: (placeId: string) => void
  /** Only the dashboard calls this: its answer is reused instead of querying the place again. */
  reportDashboard: (report: DashboardReport | null) => void
  /** Demo mode: nothing is monitored and no notice can be created. */
  demo: boolean
}

export const PlacesContext = createContext<PlacesContextValue | null>(null)

export function usePlaces(): PlacesContextValue {
  const value = useContext(PlacesContext)
  if (value === null) throw new Error('usePlaces must be used inside <PlacesProvider>')
  return value
}
