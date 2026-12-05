import { render } from '@testing-library/react'
import type { ReactElement } from 'react'
import { MemoryRouter } from 'react-router-dom'
import type { InitialEntry } from 'react-router-dom'
import { vi } from 'vitest'
import { LanguageProvider } from '../context/LanguageContext'
import { PlacesProvider } from '../context/PlacesProvider'
import riskMock from '../mocks/risk.json'
import type { HazardAlert, RiskResponse } from '../types/api'

export const AREQUIPA = { lat: -16.409, lon: -71.537 }

/** Fresh deep copy of the contract mock so tests can mutate it freely. */
export function makeRisk(overrides: Partial<RiskResponse> = {}): RiskResponse {
  const base = JSON.parse(JSON.stringify(riskMock)) as RiskResponse
  return { ...base, ...overrides }
}

export function makeAlert(overrides: Partial<HazardAlert> = {}): HazardAlert {
  return { ...makeRisk().alerts[0], ...overrides }
}

export function renderWithProviders(ui: ReactElement, entries: InitialEntry[] = ['/']) {
  return render(
    <LanguageProvider>
      <MemoryRouter initialEntries={entries}>
        <PlacesProvider>{ui}</PlacesProvider>
      </MemoryRouter>
    </LanguageProvider>,
  )
}

type GeoMode = 'ok' | 'denied' | 'none'

interface GeoOptions {
  coords?: { lat: number; lon: number }
  accuracy?: number
  /** Position returned by getCurrentPosition (the "fresh" fix). Defaults to `coords`. */
  fresh?: { lat: number; lon: number; accuracy?: number }
  /** getCurrentPosition fails with this code (1 denied, 2 unavailable, 3 timeout). */
  freshError?: 1 | 2 | 3
}

/** Install a fake navigator.geolocation. `none` removes it (unsupported browser). */
export function mockGeolocation(mode: GeoMode, options: GeoOptions = {}) {
  const coords = options.coords ?? AREQUIPA
  if (mode === 'none') {
    Reflect.deleteProperty(navigator, 'geolocation')
    return { watchPosition: vi.fn(), clearWatch: vi.fn(), getCurrentPosition: vi.fn() }
  }
  const watchPosition = vi.fn(
    (success: PositionCallback, error?: PositionErrorCallback | null) => {
      if (mode === 'ok') {
        success({
          coords: { latitude: coords.lat, longitude: coords.lon, accuracy: options.accuracy ?? 38 },
        } as GeolocationPosition)
      } else {
        error?.({ code: 1, message: 'denied' } as GeolocationPositionError)
      }
      return 1
    },
  )
  const getCurrentPosition = vi.fn(
    (
      success: PositionCallback,
      error?: PositionErrorCallback | null,
      _opts?: PositionOptions,
    ) => {
      if (options.freshError || mode === 'denied') {
        error?.({ code: options.freshError ?? 1, message: 'error' } as GeolocationPositionError)
        return
      }
      const fresh = options.fresh ?? { ...coords, accuracy: options.accuracy ?? 38 }
      success({
        coords: {
          latitude: fresh.lat,
          longitude: fresh.lon,
          accuracy: fresh.accuracy ?? options.accuracy ?? 38,
        },
      } as GeolocationPosition)
    },
  )
  const clearWatch = vi.fn()
  Object.defineProperty(navigator, 'geolocation', {
    value: { watchPosition, clearWatch, getCurrentPosition },
    configurable: true,
  })
  return { watchPosition, clearWatch, getCurrentPosition }
}