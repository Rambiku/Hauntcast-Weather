import riskMock from '../mocks/risk.json'
import type { HazardAlert, Level, Recommendation, RiskResponse } from '../types/api'
import { toLevel } from './levels'

/**
 * Demo mode, for the video and for trying every hazard background without waiting
 * for a real disaster: add `?demo=<hazard slug>&level=<0-4>` to the URL, or
 * `?demo=calm` for a quiet night. `&also=lluvia_intensa:2,niebla:1` adds other
 * possible risks (never above the main one). The page always shows a
 * "simulated" banner, so a demo can never be mistaken for a real alert.
 */
export interface DemoHazard {
  hazard: string
  level: Level
}

export interface DemoParams {
  hazard: string | null
  level: Level
  also: DemoHazard[]
}

const MAX_EXTRA = 4

/** HazardAlert.source of every simulated alert. */
export const DEMO_SOURCE = 'demo'

/** `slug:level` pairs, each capped at the main level so the main hazard stays first. */
function parseAlso(raw: string | null, main: string, mainLevel: Level): DemoHazard[] {
  if (!raw) return []
  const seen = new Set([main])
  const out: DemoHazard[] = []
  for (const part of raw.split(',')) {
    const match = /^([a-z_]+):([1-4])$/.exec(part.trim())
    if (!match || seen.has(match[1])) continue
    seen.add(match[1])
    out.push({ hazard: match[1], level: toLevel(Math.min(Number(match[2]), mainLevel)) })
    if (out.length === MAX_EXTRA) break
  }
  // Same order as the backend: higher level first.
  return out.sort((a, b) => b.level - a.level)
}

export function demoParams(search: string = typeof window === 'undefined' ? '' : window.location.search): DemoParams | null {
  const params = new URLSearchParams(search)
  const demo = params.get('demo')
  if (!demo || !/^[a-z_]+$/.test(demo)) return null
  if (demo === 'calm') return { hazard: null, level: 0, also: [] }
  const raw = Number(params.get('level') ?? '3')
  const level = Number.isFinite(raw) ? toLevel(raw) : 3
  return { hazard: demo, level, also: parseAlso(params.get('also'), demo, level) }
}

/** True for the alerts built by demo mode (`source === 'demo'`), whatever the URL says. */
export function isSimulated(alert: Pick<HazardAlert, 'source'>): boolean {
  return alert.source === DEMO_SOURCE
}

/**
 * The demo query string (`?demo=..&level=..&also=..`, only those keys, only when valid)
 * to carry over when opening an alert and coming back, so the simulation survives
 * navigation and reloads. Empty string outside demo mode.
 */
export function demoSearch(search: string = typeof window === 'undefined' ? '' : window.location.search): string {
  const params = new URLSearchParams(search)
  if (demoParams(search) === null) return ''
  const kept = new URLSearchParams()
  for (const key of ['demo', 'level', 'also']) {
    const value = params.get(key)
    if (value !== null) kept.set(key, value)
  }
  return `?${kept.toString()}`
}

export function buildDemoRisk(demo: DemoParams, recommendation: Recommendation | null): RiskResponse {
  const base = structuredClone(riskMock) as unknown as RiskResponse
  const now = new Date().toISOString()
  base.updated_at = now
  base.current_weather = { ...base.current_weather, observed_at: now }
  base.sources_status = base.sources_status.map((s) => ({ ...s, ok: true, error: null }))
  base.overall_level = demo.level

  if (demo.hazard === null) {
    base.alerts = []
    base.recommendations = {}
    return base
  }

  const [first] = base.alerts
  const simulated = ({ hazard, level }: DemoHazard): HazardAlert => ({
    ...first,
    id: `demo-${hazard}-${level}`,
    hazard,
    level,
    kind: 'official',
    source: DEMO_SOURCE,
    issued_at: now,
    title: 'Simulated alert (demo mode) / Alerta simulada (modo demo)',
    description: 'This alert is simulated to show the interface.',
    official_recommendation: null,
    area_name: null,
    source_url: null,
  })
  base.alerts = [simulated({ hazard: demo.hazard, level: demo.level }), ...demo.also.map(simulated)]
  base.recommendations = recommendation ? { [demo.hazard]: recommendation } : {}
  return base
}
