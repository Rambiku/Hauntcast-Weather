import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { mockGeolocation } from '../test/utils'
import { TIME_THRESHOLD_MS, shouldEmit, useLocation } from './useLocation'

const HERE = { lat: -16.409, lon: -71.537 }
// ~0.5 km and ~5 km north of HERE (1 degree of latitude is ~111 km).
const NEAR = { lat: HERE.lat + 0.0045, lon: HERE.lon }
const FAR = { lat: HERE.lat + 0.045, lon: HERE.lon }

describe('shouldEmit (1 km / 10 min guard)', () => {
  const prev = { ...HERE, at: 1_000_000 }

  it('always emits the first fix', () => {
    expect(shouldEmit(null, HERE, 0)).toBe(true)
  })

  it('ignores small movement soon after the last fix', () => {
    expect(shouldEmit(prev, NEAR, prev.at + 60_000)).toBe(false)
  })

  it('emits when the user moved more than 1 km', () => {
    expect(shouldEmit(prev, FAR, prev.at + 60_000)).toBe(true)
  })

  it('emits once 10 minutes have passed even without movement', () => {
    expect(shouldEmit(prev, HERE, prev.at + TIME_THRESHOLD_MS)).toBe(true)
  })

  it('does not emit just before 10 minutes', () => {
    expect(shouldEmit(prev, HERE, prev.at + TIME_THRESHOLD_MS - 1)).toBe(false)
  })
})

describe('useLocation', () => {
  afterEach(() => {
    mockGeolocation('none')
  })

  it('returns coordinates once the browser reports a position', () => {
    mockGeolocation('ok', { coords: HERE })
    const { result } = renderHook(() => useLocation())
    expect(result.current.coords).toEqual(HERE)
    expect(result.current.permissionDenied).toBe(false)
    expect(result.current.loading).toBe(false)
  })

  it('flags permissionDenied when the user refuses', () => {
    mockGeolocation('denied')
    const { result } = renderHook(() => useLocation())
    expect(result.current.coords).toBeNull()
    expect(result.current.permissionDenied).toBe(true)
    expect(result.current.loading).toBe(false)
  })

  it('treats a browser without geolocation as denied', () => {
    mockGeolocation('none')
    const { result } = renderHook(() => useLocation())
    expect(result.current.permissionDenied).toBe(true)
    expect(result.current.coords).toBeNull()
  })

  it('stops watching on unmount', () => {
    const geo = mockGeolocation('ok', { coords: HERE })
    const { unmount } = renderHook(() => useLocation())
    unmount()
    expect(geo.clearWatch).toHaveBeenCalledWith(1)
  })

  it('lets a manually selected city override the GPS position', () => {
    mockGeolocation('ok', { coords: HERE })
    const { result } = renderHook(() => useLocation())
    act(() => result.current.selectManual({ lat: 25.77, lon: -80.19 }))
    expect(result.current.coords).toEqual({ lat: 25.77, lon: -80.19 })
    expect(result.current.isManual).toBe(true)

    act(() => result.current.requestFreshPosition())
    expect(result.current.coords).toEqual(HERE)
    expect(result.current.isManual).toBe(false)
    expect(result.current.origin).toBe('gps')
  })

  it('reports origin and device accuracy', () => {
    mockGeolocation('ok', { coords: HERE, accuracy: 38 })
    const { result } = renderHook(() => useLocation())
    expect(result.current.origin).toBe('gps')
    expect(result.current.accuracyM).toBe(38)
    act(() => result.current.selectManual({ lat: 25.77, lon: -80.19 }))
    expect(result.current.origin).toBe('search')
    expect(result.current.accuracyM).toBeNull()
  })

  it('asks the browser for a NEW position (maximumAge 0) and bumps the refresh nonce', () => {
    const geo = mockGeolocation('ok', {
      coords: HERE,
      fresh: { lat: HERE.lat + 0.01, lon: HERE.lon, accuracy: 12 },
    })
    const { result } = renderHook(() => useLocation())
    expect(result.current.refreshNonce).toBe(0)

    act(() => result.current.requestFreshPosition())

    expect(geo.getCurrentPosition).toHaveBeenCalledTimes(1)
    expect(geo.getCurrentPosition.mock.calls[0][2]).toMatchObject({ maximumAge: 0 })
    expect(result.current.coords).toEqual({ lat: HERE.lat + 0.01, lon: HERE.lon })
    expect(result.current.accuracyM).toBe(12)
    expect(result.current.refreshNonce).toBe(1)
    expect(result.current.refreshError).toBeNull()
  })

  it.each([
    [1, 'denied'],
    [2, 'unavailable'],
    [3, 'timeout'],
  ] as const)('reports a failed fresh position (code %i) and keeps the current one', (code, kind) => {
    mockGeolocation('ok', { coords: HERE, freshError: code })
    const { result } = renderHook(() => useLocation())
    act(() => result.current.requestFreshPosition())
    expect(result.current.refreshError).toBe(kind)
    expect(result.current.coords).toEqual(HERE)
    expect(result.current.refreshNonce).toBe(0)
    expect(result.current.refreshing).toBe(false)
  })
})
