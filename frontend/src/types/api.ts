// TypeScript shapes for every response in docs/api-contract.md.
// Keep in sync with the contract; changing it needs both teammates' approval.

export type Level = 0 | 1 | 2 | 3 | 4

export interface Location {
  lat: number
  lon: number
  country_code: string
  region: string | null
  city: string | null
}

export interface SourceStatus {
  source: string
  ok: boolean
  error: string | null
}

export interface HazardAlert {
  id: string
  hazard: string
  level: Level
  kind: 'official' | 'estimated'
  source: string
  title: string
  description: string
  official_recommendation: string | null
  area_name: string | null
  starts_at: string
  ends_at: string | null
  source_url: string | null
}

export interface Recommendation {
  before: string[]
  during: string[]
  after: string[]
  source: string
}

export interface EmergencyNumber {
  label: string
  number: string
}

export interface RiskResponse {
  location: Location
  overall_level: Level
  updated_at: string
  sources_status: SourceStatus[]
  alerts: HazardAlert[]
  recommendations: Record<string, Recommendation>
  emergency_numbers: EmergencyNumber[]
}

export interface RecommendationResponse extends Recommendation {
  hazard: string
  country: string
}

export interface HazardItem {
  slug: string
  name_en: string
  group: 'water' | 'cold_heat' | 'wind_sea' | 'earth_fire_air'
  mvp: boolean
}

export interface HazardsResponse {
  hazards: HazardItem[]
}

export interface LocationResult {
  name: string
  region: string | null
  country_code: string
  lat: number
  lon: number
}

export interface SearchResponse {
  results: LocationResult[]
}
