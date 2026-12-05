import { useCallback, useEffect, useState } from 'react'
import { NOTICES_EVENT, NOTICES_KEY, dismissNotice, loadNotices, type PlaceNotice } from '../lib/placeLevels'

/** Unseen "risk rose" notices of the saved places (kept across reloads and tabs). */
export function usePlaceNotices(): { notices: PlaceNotice[]; dismiss: (id: string) => void } {
  const [all, setAll] = useState<PlaceNotice[]>(loadNotices)

  useEffect(() => {
    const refresh = () => setAll(loadNotices())
    const onStorage = (event: StorageEvent) => {
      if (event.key === NOTICES_KEY || event.key === null) refresh()
    }
    window.addEventListener(NOTICES_EVENT, refresh)
    window.addEventListener('storage', onStorage)
    return () => {
      window.removeEventListener(NOTICES_EVENT, refresh)
      window.removeEventListener('storage', onStorage)
    }
  }, [])

  const dismiss = useCallback((id: string) => dismissNotice(id), [])

  return { notices: all.filter((n) => !n.seen), dismiss }
}