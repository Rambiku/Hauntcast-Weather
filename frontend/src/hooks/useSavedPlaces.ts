import { useCallback, useEffect, useMemo, useState } from 'react'
import { forgetPlace } from '../lib/placeLevels'
import {
  PLACES_KEY,
  PLACES_LIMIT,
  addPlace,
  loadPlaces,
  persistPlaces,
  removePlace,
  type SavedPlace,
} from '../lib/places'

export interface UseSavedPlacesResult {
  places: SavedPlace[]
  has: (id: string) => boolean
  /** Saves the place unless it is already there or the limit is reached. */
  save: (place: SavedPlace) => 'added' | 'duplicate' | 'limit'
  remove: (id: string) => void
  limitReached: boolean
}

export function useSavedPlaces(): UseSavedPlacesResult {
  const [places, setPlaces] = useState<SavedPlace[]>(loadPlaces)

  // Another tab changed the list: follow it.
  useEffect(() => {
    const onStorage = (event: StorageEvent) => {
      if (event.key === PLACES_KEY || event.key === null) setPlaces(loadPlaces())
    }
    window.addEventListener('storage', onStorage)
    return () => window.removeEventListener('storage', onStorage)
  }, [])

  const save = useCallback((place: SavedPlace) => {
    // Read from storage, not from state: two quick clicks or two tabs still cannot duplicate.
    const result = addPlace(loadPlaces(), place)
    if (!result.added) return result.reason
    persistPlaces(result.places)
    setPlaces(result.places)
    return 'added'
  }, [])

  const remove = useCallback((id: string) => {
    const next = removePlace(loadPlaces(), id)
    persistPlaces(next)
    forgetPlace(id)
    setPlaces(next)
  }, [])

  const has = useCallback((id: string) => places.some((p) => p.id === id), [places])

  return useMemo(
    () => ({ places, has, save, remove, limitReached: places.length >= PLACES_LIMIT }),
    [places, has, save, remove],
  )
}