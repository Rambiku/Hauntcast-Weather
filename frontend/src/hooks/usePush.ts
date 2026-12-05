import { useCallback, useEffect, useRef, useState } from 'react'
import { fetchPushConfig } from '../api/client'
import { disablePush, enablePush, loadRegistration, pushSupport, syncPush } from '../lib/push'
import type { SavedPlace } from '../lib/places'

export type PushState =
  | 'unsupported' // this browser cannot receive pushes
  | 'checking' // asking the backend whether it can send pushes (no button yet)
  | 'server-off' // the backend has no VAPID keys (or could not be asked)
  | 'denied' // the user blocked notifications for this site
  | 'off'
  | 'on'
  | 'working'
  | 'error'

export interface UsePushResult {
  state: PushState
  enable: () => Promise<void>
  disable: () => Promise<void>
}

export function usePush(places: SavedPlace[], lang: 'en' | 'es'): UsePushResult {
  const [state, setState] = useState<PushState>(() => {
    if (pushSupport() === 'unsupported') return 'unsupported'
    if (Notification.permission === 'denied') return 'denied'
    return loadRegistration() && Notification.permission === 'granted' ? 'on' : 'checking'
  })

  // The "turn on" button only appears once the server confirms it can send pushes. Before Web
  // Push is activated (no VAPID keys) the answer is `enabled: false`, so the browser is never
  // asked for permission. An unreachable backend counts as "not available right now".
  useEffect(() => {
    if (state !== 'checking') return
    let cancelled = false
    fetchPushConfig()
      .then((config) => {
        if (!cancelled) setState(config.enabled && config.public_key ? 'off' : 'server-off')
      })
      .catch(() => {
        if (!cancelled) setState('server-off')
      })
    return () => {
      cancelled = true
    }
  }, [state])

  // The list of watched places on the server follows the saved places and the language.
  // The latest list is read through a ref; the effect re-runs only when the ids change.
  const placesRef = useRef(places)
  useEffect(() => {
    placesRef.current = places
  }, [places])
  const signature = places.map((p) => p.id).join('|')
  useEffect(() => {
    if (state !== 'on') return
    let cancelled = false
    syncPush(placesRef.current, lang)
      .then((result) => {
        if (!cancelled && result === 'lost') setState('checking')
      })
      .catch(() => {
        // Temporary failure: the next change tries again.
      })
    return () => {
      cancelled = true
    }
    // `places` content is represented by `signature`.
  }, [state, signature, lang])

  const enable = useCallback(async () => {
    setState('working')
    try {
      const result = await enablePush(places, lang)
      setState(
        result === 'on'
          ? 'on'
          : result === 'dismissed'
            ? 'off'
            : result, // denied | server-off | unsupported
      )
    } catch {
      setState('error')
    }
  }, [places, lang])

  const disable = useCallback(async () => {
    setState('working')
    try {
      await disablePush()
      setState('off')
    } catch {
      setState('error')
    }
  }, [])

  return { state, enable, disable }
}