import riskMock from '../mocks/risk.json'
import { buildDemoRisk, demoParams } from '../lib/demo'
import type {
  LocationResult,
  RecommendationResponse,
  RiskResponse,
  SearchResponse,
} from '../types/api'

/**
 * Phase 1 switch. `true` serves src/mocks/risk.json instead of calling the
 * backend. Milestone B flips this to `false` (see tasks.md, Task 12).
 */
export const USE_MOCK = false

const API_PREFIX = '/api/v1'

function baseUrl(): string {
  // In dev the Vite proxy forwards /api to Django. In production the build
  // reads the backend origin from VITE_API_BASE_URL.
  if (import.meta.env.PROD) {
    return (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? ''
  }
  return ''
}

export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

async function getJson<T>(path: string, params: Record<string, string>): Promise<T> {
  const query = new URLSearchParams(params).toString()
  const url = `${baseUrl()}${API_PREFIX}${path}?${query}`

  let response: Response
  try {
    response = await fetch(url)
  } catch (cause) {
    // fetch only rejects on network failure; status 0 marks "unreachable".
    throw new ApiError(0, cause instanceof Error ? cause.message : 'Network error')
  }

  if (!response.ok) {
    let message = response.statusText || `HTTP ${response.status}`
    try {
      const body = (await response.json()) as { error?: string; detail?: string }
      message = body.error ?? message
    } catch {
      // Body was not JSON; keep the status text.
    }
    throw new ApiError(response.status, message)
  }

  return (await response.json()) as T
}

/** Coordinates are sent with 5 decimals (about 1 m): no false precision, stable cache keys. */
const round5 = (n: number) => String(Math.round(n * 1e5) / 1e5)

export async function fetchRisk(
  lat: number,
  lon: number,
  options: { refresh?: boolean } = {},
): Promise<RiskResponse> {
  if (USE_MOCK) {
    return riskMock as unknown as RiskResponse
  }
  const demo = demoParams()
  if (demo) {
    let rec = null
    if (demo.hazard) {
      try {
        rec = await fetchRecommendations(demo.hazard, 'PE')
      } catch {
        // No recommendations for this hazard: the demo still shows the scene.
      }
    }
    return buildDemoRisk(demo, rec)
  }
  const params: Record<string, string> = { lat: round5(lat), lon: round5(lon) }
  if (options.refresh) params.refresh = 'true'
  return getJson<RiskResponse>('/risk', params)
}

export async function searchCities(q: string): Promise<LocationResult[]> {
  const body = await getJson<SearchResponse>('/locations/search', { q })
  return body.results
}

export async function fetchRecommendations(
  hazard: string,
  country: string,
): Promise<RecommendationResponse> {
  return getJson<RecommendationResponse>('/recommendations', { hazard, country })
}
