import type { HazardAlert } from '../types/api'

/**
 * The backend sorts `alerts` by the documented priority rule (level, official,
 * known probability, temporal proximity; see docs/api-contract.md). The
 * frontend does not re-sort: the first alert is the featured one.
 */
export function pickTopAlert(alerts: HazardAlert[]): HazardAlert | null {
  return alerts[0] ?? null
}
