import riskMock from '../mocks/risk.json'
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

export async function fetchRisk(lat: number, lon: number): Promise<RiskResponse> {
  if (USE_MOCK) {
    return riskMock as RiskResponse
  }
  return getJson<RiskResponse>('/risk', { lat: String(lat), lon: String(lon) })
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
