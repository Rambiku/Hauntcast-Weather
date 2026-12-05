import { renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, fetchRisk } from '../api/client'
import { getReference, loadNotices } from '../lib/placeLevels'
import type { SavedPlace } from '../lib/places'
import { makeAlert, makeRisk } from '../test/utils'
import type { Level, RiskResponse } from '../types/api'
import { WATCH_INTERVAL_MS, WATCH_TICK_MS, usePlaceWatcher } from './usePlaceWatcher'

vi.mock('../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/client')>()),
  fetchRisk: vi.fn(),
}))

const mockedRisk = vi.mocked(fetchRisk)

const A: SavedPlace = { id: 'PE:-16.41:-71.54', name: 'Arequipa', region: 'Arequipa', country_code: 'PE', lat: -16.409, lon: -71.537, saved_at: 'x' }
const B: SavedPlace = { id: 'US:25.77:-80.19', name: 'Miami', region: 'Florida', country_code: 'US', lat: 25.77, lon: -80.19, saved_at: 'x' }

function risk(level: Level): RiskResponse {
  const base = makeRisk()
  base.overall_level = level
  base.sources_status = [{ source: 'open_meteo', ok: true, error: null }]
  base.alerts = level > 0 ? [makeAlert({ level, id: `alert-${level}` })] : []
  return base
}

const calls = (place: SavedPlace) => mockedRisk.mock.calls.filter(([lat, lon]) => lat === place.lat && lon === place.lon).length

let lastChecked: Map<string, number>

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: false })
  window.localStorage.clear()
  mockedRisk.mockReset()
  lastChecked = new Map()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('usePlaceWatcher', () => {
  it('reads every saved place except the excluded one, then each again after 10 minutes', async () => {
    mockedRisk.mockResolvedValue(risk(1))
    renderHook(() => usePlaceWatcher({ places: [A, B], excludeId: A.id, enabled: true, lastChecked }))
    await vi.advanceTimersByTimeAsync(0)
    expect(calls(B)).toBe(1)
    expect(calls(A)).toBe(0) // the dashboard reads it
    expect(getReference(B.id)).toBe(1) // first valid reading = reference

    await vi.advanceTimersByTimeAsync(WATCH_INTERVAL_MS - WATCH_TICK_MS)
    expect(calls(B)).toBe(1) // ticks before the place is due do not query
    await vi.advanceTimersByTimeAsync(WATCH_TICK_MS)
    expect(calls(B)).toBe(2)
  })

  it('a place read by someone else recently (the dashboard) is not read again', async () => {
    mockedRisk.mockResolvedValue(risk(1))
    lastChecked.set(A.id, Date.now())
    renderHook(() => usePlaceWatcher({ places: [A], excludeId: null, enabled: true, lastChecked }))
    await vi.advanceTimersByTimeAsync(WATCH_INTERVAL_MS - WATCH_TICK_MS)
    expect(calls(A)).toBe(0)
    await vi.advanceTimersByTimeAsync(WATCH_TICK_MS)
    expect(calls(A)).toBe(1)
  })

  it('raises ONE notice when a watched place rises and not again for the same level', async () => {
    mockedRisk.mockResolvedValueOnce(risk(1)).mockResolvedValueOnce(risk(3)).mockResolvedValue(risk(3))
    renderHook(() => usePlaceWatcher({ places: [B], excludeId: null, enabled: true, lastChecked }))
    await vi.advanceTimersByTimeAsync(0)
    expect(loadNotices()).toHaveLength(0)
    await vi.advanceTimersByTimeAsync(WATCH_INTERVAL_MS)
    expect(loadNotices()).toHaveLength(1)
    expect(loadNotices()[0]).toMatchObject({ place_name: 'Miami', from: 1, to: 3 })
    await vi.advanceTimersByTimeAsync(WATCH_INTERVAL_MS * 2)
    expect(loadNotices()).toHaveLength(1)
  })

  it('a failed query changes nothing and the next good one is compared with the last valid level', async () => {
    mockedRisk
      .mockResolvedValueOnce(risk(2))
      .mockRejectedValueOnce(new ApiError(503, 'down'))
      .mockResolvedValueOnce(risk(2))
    renderHook(() => usePlaceWatcher({ places: [B], excludeId: null, enabled: true, lastChecked }))
    await vi.advanceTimersByTimeAsync(0)
    await vi.advanceTimersByTimeAsync(WATCH_INTERVAL_MS)
    expect(getReference(B.id)).toBe(2)
    await vi.advanceTimersByTimeAsync(WATCH_INTERVAL_MS)
    expect(calls(B)).toBe(3)
    expect(loadNotices()).toHaveLength(0) // 2 -> (error) -> 2 is not a rise
  })

  it('a tab that becomes visible again, or re-renders, never start a second pass at the same time', async () => {
    let release!: (r: RiskResponse) => void
    mockedRisk.mockImplementationOnce(() => new Promise((resolve) => (release = resolve))).mockResolvedValue(risk(1))
    const { rerender } = renderHook((props: { excludeId: string | null }) =>
      usePlaceWatcher({ places: [A, B], excludeId: props.excludeId, enabled: true, lastChecked }),
    { initialProps: { excludeId: null as string | null } })
    await vi.advanceTimersByTimeAsync(0)
    expect(mockedRisk).toHaveBeenCalledTimes(1) // A in flight

    document.dispatchEvent(new Event('visibilitychange'))
    rerender({ excludeId: 'XX:0.00:0.00' })
    await vi.advanceTimersByTimeAsync(WATCH_TICK_MS)
    expect(mockedRisk).toHaveBeenCalledTimes(1) // still one query: nothing overlapped

    release(risk(1))
    await vi.advanceTimersByTimeAsync(0)
    expect(calls(A)).toBe(1)
    expect(calls(B)).toBe(1) // the pass continued in order, each place once
  })

  it('does nothing when disabled (demo mode, dashboard still loading) or with no saved places', async () => {
    renderHook(() => usePlaceWatcher({ places: [A, B], excludeId: null, enabled: false, lastChecked }))
    renderHook(() => usePlaceWatcher({ places: [], excludeId: null, enabled: true, lastChecked }))
    await vi.advanceTimersByTimeAsync(WATCH_INTERVAL_MS * 2)
    expect(mockedRisk).not.toHaveBeenCalled()
  })

  it('stops when the app is closed', async () => {
    mockedRisk.mockResolvedValue(risk(1))
    const { unmount } = renderHook(() => usePlaceWatcher({ places: [B], excludeId: null, enabled: true, lastChecked }))
    await vi.advanceTimersByTimeAsync(0)
    unmount()
    mockedRisk.mockClear()
    await vi.advanceTimersByTimeAsync(WATCH_INTERVAL_MS * 3)
    expect(mockedRisk).not.toHaveBeenCalled()
  })

  it('forgets the answer of a place removed while its query was running', async () => {
    let release!: (r: RiskResponse) => void
    mockedRisk.mockImplementationOnce(() => new Promise((resolve) => (release = resolve)))
    const { rerender } = renderHook((props: { places: SavedPlace[] }) =>
      usePlaceWatcher({ places: props.places, excludeId: null, enabled: true, lastChecked }),
    { initialProps: { places: [B] } })
    await vi.advanceTimersByTimeAsync(0)
    rerender({ places: [] })
    release(risk(2))
    await vi.advanceTimersByTimeAsync(0)
    expect(getReference(B.id)).toBeNull()
  })
})
