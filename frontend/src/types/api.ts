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
  source_url: string | null
  issued_at: string | null
  issued_precision: 'date' | 'datetime' | null
  /** Validity from the source. null = the source does not say. */
  starts_at: string | null
  ends_at: string | null
  peak_starts_at: string | null
  peak_ends_at: string | null
  /** Only when the source supplies it. Never derived from the level. */
  probability_percent: number | null
  probability_basis: string | null
  /** Estimated alerts only. Separate from the Skull Scale name. */
  intensity: 'moderate' | 'high' | 'extreme' | null
  scope: 'point' | 'area' | 'municipality' | 'regional' | null
  resolution_km: number | null
  distance_km: number | null
}

export interface CurrentWeather {
  status: 'ok' | 'unavailable'
  source: string | null
  observed_at: string | null
  temperature_c: number | null
  apparent_temperature_c: number | null
  relative_humidity_pct: number | null
  weather_code: number | null
  is_day: boolean | null
  wind_speed_kmh: number | null
  wind_gusts_kmh: number | null
  temp_max_c: number | null
  temp_min_c: number | null
  scope: string | null
  resolution_km: number | null
  grid_distance_km: number | null
  error: string | null
}

export type RecommendationPhase = 'before' | 'during' | 'after'

export interface Recommendation {
  before: string[]
  during: string[]
  after: string[]
  /**
   * Translations of the three lists. `es.<phase>[i]` translates `<phase>[i]`;
   * an action without a Spanish text repeats its English text. Optional because a
   * response saved before this field existed (sessionStorage) does not have it.
   */
  translations?: { es?: Partial<Record<RecommendationPhase, string[]>> }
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
  current_weather: CurrentWeather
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
