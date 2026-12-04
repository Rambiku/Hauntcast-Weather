import { describe, expect, it } from 'vitest'
import hazards from '../mocks/hazards.json'
import riskMock from '../mocks/risk.json'
import type { RiskResponse } from '../types/api'
import { deriveAtmosphere, moodForHazard, moodForWeather, themeForHazard } from './atmosphere'
import { buildDemoRisk, demoParams } from './demo'

const base = riskMock as unknown as RiskResponse

describe('atmosphere', () => {
  it('gives every catalog hazard its own scenery', () => {
    for (const { slug } of hazards.hazards) {
      expect(moodForHazard(slug)).not.toBe('calm')
    }
  })

  it('follows the featured alert and its level', () => {
    const risk = { ...base, overall_level: 4 as const, alerts: [{ ...base.alerts[0], hazard: 'sismo' }] }
    expect(deriveAtmosphere(risk)).toEqual({ mood: 'quake', intensity: 4, ground: null, theme: 'quake' })
  })

  it('sends a mud flow down the street for a huayco and water for a flood', () => {
    const huayco = { ...base, overall_level: 3 as const, alerts: [{ ...base.alerts[0], hazard: 'huayco' }] }
    expect(deriveAtmosphere(huayco)).toEqual({ mood: 'rain', intensity: 3, ground: 'mud', theme: 'mud' })
    const flood = { ...base, overall_level: 2 as const, alerts: [{ ...base.alerts[0], hazard: 'inundacion' }] }
    expect(deriveAtmosphere(flood).ground).toBe('water')
  })

  it('tints the interface to match the hazard', () => {
    expect(themeForHazard('helada')).toBe('frost')
    expect(themeForHazard('niebla')).toBe('fog')
    expect(themeForHazard('volcan')).toBe('ash')
    expect(themeForHazard('inundacion')).toBe('flood')
    for (const { slug } of hazards.hazards) {
      expect(themeForHazard(slug)).not.toBe('night')
    }
  })

  it('uses the real weather softly when there is no alert', () => {
    const rainy = {
      ...base,
      overall_level: 0 as const,
      alerts: [],
      current_weather: { ...base.current_weather, weather_code: 63 },
    }
    expect(deriveAtmosphere(rainy)).toEqual({ mood: 'rain', intensity: 1, ground: null, theme: 'rain' })
    expect(moodForWeather(95)).toBe('storm')
    expect(moodForWeather(45)).toBe('fog')
    expect(moodForWeather(null)).toBe('calm')
  })
})

describe('demo mode', () => {
  it('is off without the query parameter and rejects odd values', () => {
    expect(demoParams('')).toBeNull()
    expect(demoParams('?demo=<script>')).toBeNull()
  })

  it('builds a clearly simulated alert for the requested hazard and level', () => {
    const params = demoParams('?demo=sismo&level=4')
    expect(params).toEqual({ hazard: 'sismo', level: 4, also: [] })
    const risk = buildDemoRisk(params!, null)
    expect(risk.overall_level).toBe(4)
    expect(risk.alerts).toHaveLength(1)
    expect(risk.alerts[0]).toMatchObject({ hazard: 'sismo', level: 4, source: 'demo' })
    expect(risk.alerts[0].title).toMatch(/simulated/i)
  })

  it('adds other possible risks below the main one', () => {
    const params = demoParams('?demo=huayco&level=3&also=lluvia_intensa:2,sismo:4,huayco:1,bad,niebla:1')!
    // Capped at the main level, no duplicate of the main hazard, invalid parts ignored.
    expect(params.also).toEqual([
      { hazard: 'sismo', level: 3 },
      { hazard: 'lluvia_intensa', level: 2 },
      { hazard: 'niebla', level: 1 },
    ])
    const risk = buildDemoRisk(params, null)
    expect(risk.alerts.map((a) => a.hazard)).toEqual(['huayco', 'sismo', 'lluvia_intensa', 'niebla'])
    expect(risk.alerts.every((a) => a.source === 'demo')).toBe(true)
  })

  it('supports a calm night', () => {
    const risk = buildDemoRisk(demoParams('?demo=calm')!, null)
    expect(risk.alerts).toHaveLength(0)
    expect(risk.overall_level).toBe(0)
    expect(risk.sources_status.every((s) => s.ok)).toBe(true)
  })
})
