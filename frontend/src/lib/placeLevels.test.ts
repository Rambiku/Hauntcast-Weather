import { beforeEach, describe, expect, it } from 'vitest'
import cases from '../../../tests/fixtures/place_level_cases.json'
import { makeAlert, makeRisk } from '../test/utils'
import type { HazardAlert, Level, RiskResponse, SourceStatus } from '../types/api'
import {
  LEVELS_KEY,
  NOTICES_KEY,
  NOTICE_DEBOUNCE_MS,
  dismissNotice,
  evaluateReading,
  findNoticeAlert,
  forgetPlace,
  getReference,
  loadNotices,
  readingFromRisk,
  recordReading,
  type Reading,
} from './placeLevels'
import type { SavedPlace } from './places'

beforeEach(() => window.localStorage.clear())

// ---- the rule, from the file the backend tests read too ---------------------------------------
describe('evaluateReading (shared cases with the backend)', () => {
  it.each(cases.cases)('$name', (c) => {
    const decision = evaluateReading(c.reference as Level | null, c.reading as Reading)
    expect(decision.action).toBe(c.action)
    expect(decision.referenceAfter).toBe(c.reference_after)
  })

  it('only a rise can notify, and a reference never drops through a degraded reading', () => {
    for (const c of cases.cases) {
      const d = evaluateReading(c.reference as Level | null, c.reading as Reading)
      const reading = c.reading as Reading
      const providers = Object.entries(reading.sources ?? {}).filter(([name]) => !cases.relevant_sources_exclude.includes(name))
      const degradedOrBad = !reading.ok || providers.some(([, ok]) => !ok)
      if (degradedOrBad && c.reference !== null) {
        expect(d.referenceAfter).not.toBeNull()
        expect(d.referenceAfter as number).toBeGreaterThanOrEqual(c.reference as number)
      }
    }
  })
})

// ---- building risk answers ------------------------------------------------------------------
const OK: SourceStatus[] = [
  { source: 'senamhi', ok: true, error: null },
  { source: 'open_meteo', ok: true, error: null },
]
const DOWN: SourceStatus[] = [
  { source: 'senamhi', ok: false, error: 'timeout' },
  { source: 'open_meteo', ok: true, error: null },
]

function risk(level: Level, sources: SourceStatus[] = OK, alerts?: HazardAlert[]): RiskResponse {
  const base = makeRisk()
  base.overall_level = level
  base.sources_status = sources
  base.alerts = alerts ?? (level > 0 ? [makeAlert({ id: `alert-${level}`, level })] : [])
  return base
}

const place: SavedPlace = {
  id: 'PE:-16.41:-71.54',
  name: 'Arequipa',
  region: 'Arequipa',
  country_code: 'PE',
  lat: -16.409,
  lon: -71.537,
  saved_at: '2026-12-04T12:00:00.000Z',
}
const T0 = new Date('2026-12-04T12:00:00Z')
const later = (minutes: number) => new Date(T0.getTime() + minutes * 60_000)

describe('readingFromRisk', () => {
  it('describes sources, alert levels and demo data', () => {
    const r = readingFromRisk(risk(2, DOWN))
    expect(r).toMatchObject({ ok: true, overall_level: 2, sources: { senamhi: false, open_meteo: true }, simulated: false })
    expect(readingFromRisk(risk(3, OK, [makeAlert({ source: 'demo', level: 3 })])).simulated).toBe(true)
  })
})

// ---- the flow: first reading, equal, rise, drop, failure, retry --------------------------------
describe('recordReading', () => {
  it('the first valid reading sets the reference and does not notify', () => {
    expect(recordReading(place, risk(2), T0)).toBeNull()
    expect(getReference(place.id)).toBe(2)
    expect(loadNotices()).toEqual([])
  })

  it('an equal level does not notify', () => {
    recordReading(place, risk(2), T0)
    expect(recordReading(place, risk(2), later(10))).toBeNull()
    expect(loadNotices()).toHaveLength(0)
  })

  it('a confirmed rise creates ONE notice with place, from, to and the alert', () => {
    recordReading(place, risk(1), T0)
    const notice = recordReading(place, risk(3), later(10))
    expect(notice).toMatchObject({ place_id: place.id, place_name: 'Arequipa', from: 1, to: 3, seen: false })
    expect(notice?.alert?.id).toBe('alert-3')
    expect(getReference(place.id)).toBe(3)
    expect(loadNotices()).toHaveLength(1)
  })

  it('reading the same answer again (a retry, a second tab, a refetch) gives no second notice', () => {
    recordReading(place, risk(1), T0)
    const answer = risk(3)
    recordReading(place, answer, later(10))
    expect(recordReading(place, answer, later(10))).toBeNull()
    expect(recordReading(place, risk(3), later(20))).toBeNull()
    expect(loadNotices()).toHaveLength(1)
  })

  it('a drop lowers the reference silently and a later rise notifies again', () => {
    recordReading(place, risk(1), T0)
    recordReading(place, risk(3), later(10))
    expect(recordReading(place, risk(1), later(40))).toBeNull()
    expect(getReference(place.id)).toBe(1)
    expect(recordReading(place, risk(3), later(70))).not.toBeNull()
    expect(loadNotices()).toHaveLength(2)
  })

  it('the same jump twice inside the debounce window is the same rise', () => {
    recordReading(place, risk(1), T0)
    recordReading(place, risk(3), later(1))
    recordReading(place, risk(1), later(2))
    expect(recordReading(place, risk(3), later(3))).toBeNull()
    expect(NOTICE_DEBOUNCE_MS).toBe(10 * 60 * 1000)
    expect(loadNotices()).toHaveLength(1)
  })

  it('a failed query keeps the last valid level and creates no rise', () => {
    recordReading(place, risk(2), T0)
    expect(recordReading(place, null, later(10))).toBeNull()
    expect(getReference(place.id)).toBe(2)
    // and the next good answer is compared with that level, not with a gap
    expect(recordReading(place, risk(3), later(20))).toMatchObject({ from: 2, to: 3 })
  })

  it('a failed first query sets nothing', () => {
    expect(recordReading(place, null, T0)).toBeNull()
    expect(getReference(place.id)).toBeNull()
  })

  it('a source that is down never lowers the reference or fakes a rise', () => {
    recordReading(place, risk(0), T0)
    // the engine says 2 ("unknown never lowers risk") but it has no alert: not a rise
    expect(recordReading(place, risk(2, DOWN, []), later(10))).toBeNull()
    expect(getReference(place.id)).toBe(0)
    recordReading(place, risk(3), later(20))
    expect(recordReading(place, risk(1, DOWN), later(30))).toBeNull()
    expect(getReference(place.id)).toBe(3)
  })

  it('a source that is down but shows a real higher alert is a rise', () => {
    recordReading(place, risk(1), T0)
    expect(recordReading(place, risk(3, DOWN), later(10))).toMatchObject({ from: 1, to: 3 })
  })

  it('a first reading with a source down sets nothing', () => {
    expect(recordReading(place, risk(2, DOWN), T0)).toBeNull()
    expect(getReference(place.id)).toBeNull()
  })

  it('demo (simulated) data never sets a reference or a notice', () => {
    const simulated = risk(4, OK, [makeAlert({ source: 'demo', level: 4, id: 'demo-sismo-4' })])
    expect(recordReading(place, simulated, T0)).toBeNull()
    expect(getReference(place.id)).toBeNull()
    recordReading(place, risk(1), later(1))
    expect(recordReading(place, simulated, later(30))).toBeNull()
    expect(getReference(place.id)).toBe(1)
    expect(loadNotices()).toHaveLength(0)
  })

  it('each place has its own reference', () => {
    const other = { ...place, id: 'US:25.77:-80.19', name: 'Miami' }
    recordReading(place, risk(1), T0)
    recordReading(other, risk(3), T0)
    expect(recordReading(place, risk(2), later(10))).toMatchObject({ place_name: 'Arequipa', from: 1, to: 2 })
    expect(getReference(other.id)).toBe(3)
  })
})

describe('notices', () => {
  it('can be dismissed and keep their alert for the detail screen', () => {
    recordReading(place, risk(1), T0)
    const notice = recordReading(place, risk(3), later(10))!
    expect(findNoticeAlert('alert-3')).toMatchObject({ country: 'PE' })
    dismissNotice(notice.id)
    expect(loadNotices()[0].seen).toBe(true)
  })

  it('removing a place forgets its reference and its notices', () => {
    recordReading(place, risk(1), T0)
    recordReading(place, risk(3), later(10))
    forgetPlace(place.id)
    expect(getReference(place.id)).toBeNull()
    expect(loadNotices()).toEqual([])
    // saved again later: the first reading is a new reference, not a rise
    expect(recordReading(place, risk(4), later(60))).toBeNull()
  })

  it('damaged storage never crashes the rule', () => {
    window.localStorage.setItem(LEVELS_KEY, 'not json')
    window.localStorage.setItem(NOTICES_KEY, '{"x":1}')
    expect(getReference(place.id)).toBeNull()
    expect(loadNotices()).toEqual([])
    expect(recordReading(place, risk(1), T0)).toBeNull()
    expect(getReference(place.id)).toBe(1)
  })

  it('keeps only the latest 20 notices', () => {
    for (let i = 0; i < 25; i += 1) {
      const p = { ...place, id: `PE:-1.${String(i).padStart(2, '0')}:-71.00` }
      recordReading(p, risk(0), T0)
      recordReading(p, risk(1), later(1))
    }
    expect(loadNotices()).toHaveLength(20)
  })
})