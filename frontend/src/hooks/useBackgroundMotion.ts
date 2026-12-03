import { useCallback, useEffect, useState } from 'react'

const STORAGE_KEY = 'hauntcast.background.paused'

function readReducedMotion(): boolean {
  return typeof window !== 'undefined' && typeof window.matchMedia === 'function'
    ? window.matchMedia('(prefers-reduced-motion: reduce)').matches
    : false
}

function readPaused(): boolean {
  try {
    return window.localStorage.getItem(STORAGE_KEY) === '1'
  } catch {
    return false
  }
}

export interface BackgroundMotion {
  /** True when the background must not move (user choice or reduced-motion setting). */
  paused: boolean
  /** The OS asks for reduced motion: the toggle is hidden because motion is never allowed. */
  reducedMotion: boolean
  toggle: () => void
}

export function useBackgroundMotion(): BackgroundMotion {
  const [userPaused, setUserPaused] = useState(readPaused)
  const [reducedMotion, setReducedMotion] = useState(readReducedMotion)

  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return
    const query = window.matchMedia('(prefers-reduced-motion: reduce)')
    const onChange = () => setReducedMotion(query.matches)
    query.addEventListener('change', onChange)
    return () => query.removeEventListener('change', onChange)
  }, [])

  const toggle = useCallback(() => {
    setUserPaused((prev) => {
      const next = !prev
      try {
        window.localStorage.setItem(STORAGE_KEY, next ? '1' : '0')
      } catch {
        // Storage can be blocked; the choice then lasts for this visit only.
      }
      return next
    })
  }, [])

  return { paused: userPaused || reducedMotion, reducedMotion, toggle }
}
