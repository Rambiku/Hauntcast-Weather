import type { RiskResponse } from '../types/api'

const KEY = 'hauntcast.lastRisk'

/**
 * Keeps the last successful risk response in sessionStorage so the alert
 * detail screen still works after a page reload (the alert object otherwise
 * only travels through router state).
 */
export function saveRisk(risk: RiskResponse): void {
  try {
    window.sessionStorage.setItem(KEY, JSON.stringify(risk))
  } catch {
    // Storage full or unavailable: the detail screen just falls back to router state.
  }
}

export function loadRisk(): RiskResponse | null {
  try {
    const raw = window.sessionStorage.getItem(KEY)
    return raw ? (JSON.parse(raw) as RiskResponse) : null
  } catch {
    return null
  }
}
