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
    mockGeolocation('ok', HERE)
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
    const geo = mockGeolocation('ok', HERE)
    const { unmount } = renderHook(() => useLocation())
    unmount()
    expect(geo.clearWatch).toHaveBeenCalledWith(1)
  })

  it('lets a manually selected city override the GPS position', () => {
    mockGeolocation('ok', HERE)
    const { result } = renderHook(() => useLocation())
    act(() => result.current.selectManual({ lat: 25.77, lon: -80.19 }))
    expect(result.current.coords).toEqual({ lat: 25.77, lon: -80.19 })
    expect(result.current.isManual).toBe(true)

    act(() => result.current.useGps())
    expect(result.current.coords).toEqual(HERE)
    expect(result.current.isManual).toBe(false)
  })
})
