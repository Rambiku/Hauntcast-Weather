import { describe, expect, it } from 'vitest'
import { makeAlert } from '../test/utils'
import { hazardName, issuedText, periodText, probabilityText, scopeText } from './alertInfo'
import en from '../i18n/en.json'

const t = (key: string, vars?: Record<string, string | number>) => {
  const template = (en as Record<string, string>)[key] ?? key
  return vars ? template.replace(/\{(\w+)\}/g, (_, n: string) => String(vars[n])) : template
}

describe('periodText', () => {
  it('says the period is unknown instead of showing another time', () => {
    const alert = makeAlert({ starts_at: null, ends_at: null, issued_at: '2026-11-25T00:00:00Z' })
    expect(periodText(alert, 'en', t)).toBe('Period not provided by the source')
  })

  it('shows start only, end only and a full range', () => {
    expect(periodText(makeAlert({ starts_at: '2026-11-25T12:00:00Z', ends_at: null }), 'en', t)).toMatch(/^From /)
    expect(periodText(makeAlert({ starts_at: null, ends_at: '2026-11-25T12:00:00Z' }), 'en', t)).toMatch(/^Until /)
    expect(
      periodText(makeAlert({ starts_at: '2026-11-25T12:00:00Z', ends_at: '2026-11-25T15:00:00Z' }), 'en', t),
    ).toContain(' – ')
  })

  it('words earthquakes as "Occurred"', () => {
    const quake = makeAlert({ hazard: 'sismo', starts_at: '2026-11-25T12:00:00Z', ends_at: null })
    expect(periodText(quake, 'en', t)).toMatch(/^Occurred /)
  })
})

describe('probabilityText', () => {
  it.each([null, -1, 101, Number.NaN])('is unavailable for %s', (value) => {
    expect(probabilityText(makeAlert({ probability_percent: value as number | null }), t)).toBe(
      'Probability not available',
    )
  })

  it('shows 0 as a real value and never derives one from the level', () => {
    expect(probabilityText(makeAlert({ probability_percent: 0 }), t)).toContain('0%')
    expect(probabilityText(makeAlert({ level: 4, probability_percent: null }), t)).toBe(
      'Probability not available',
    )
  })
})

describe('scopeText', () => {
  it('never calls a regional event "at your location"', () => {
    const text = scopeText(makeAlert({ scope: 'regional', distance_km: 312.6 }), t)
    expect(text).toBe('Regional event, 313 km from you')
    expect(scopeText(makeAlert({ scope: 'regional', distance_km: null }), t)).toBe(
      'Regional event, distance unknown',
    )
  })

  it('uses one decimal below 10 km', () => {
    expect(scopeText(makeAlert({ scope: 'regional', distance_km: 4.26 }), t)).toContain('4.3 km')
  })
})

describe('issuedText', () => {
  it('shows only the date for date-precision sources', () => {
    const text = issuedText(
      makeAlert({ issued_at: '2026-11-25T00:00:00Z', issued_precision: 'date' }),
      'en',
      t,
    )
    expect(text).toContain('2026')
    expect(text).not.toMatch(/\d:\d\d/)
  })
})

describe('hazardName', () => {
  it('calls estimated heat "High temperatures" but official heat keeps its name', () => {
    expect(hazardName(makeAlert({ hazard: 'ola_calor', kind: 'estimated' }), t)).toBe('High temperatures')
    expect(hazardName(makeAlert({ hazard: 'ola_calor', kind: 'official' }), t)).toBe('Heat wave')
  })
})