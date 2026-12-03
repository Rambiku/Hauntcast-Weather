import type { HazardAlert } from '../types/api'

/** Highest level first; on a tie an official alert outranks an estimated one. */
export function pickTopAlert(alerts: HazardAlert[]): HazardAlert | null {
  if (alerts.length === 0) return null
  return [...alerts].sort((a, b) => {
    if (b.level !== a.level) return b.level - a.level
    return Number(b.kind === 'official') - Number(a.kind === 'official')
  })[0]
}
