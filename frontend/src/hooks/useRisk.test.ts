import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, fetchRisk } from '../api/client'
import { makeRisk } from '../test/utils'
import { describeError, useRisk } from './useRisk'

vi.mock('../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/client')>()),
  fetchRisk: vi.fn(),
}))

const mockedFetch = vi.mocked(fetchRisk)

const AREQUIPA = { lat: -16.409, lon: -71.537 }
const NEARBY = { lat: -16.45, lon: -71.55 }
const MIAMI = { lat: 25.77, lon: -80.19 }

beforeEach(() => {
  mockedFetch.mockReset()
})

describe('useRisk', () => {
  it('does nothing until coordinates exist', () => {
    const { result } = renderHook(() => useRisk(null))
    expect(mockedFetch).not.toHaveBeenCalled()
    expect(result.current.data).toBeNull()
  })

  it('fetches risk for the given coordinates', async () => {
    mockedFetch.mockResolvedValue(makeRisk())
    const { result } = renderHook(() => useRisk(AREQUIPA))
    await waitFor(() => expect(result.current.data).not.toBeNull())
    expect(mockedFetch).toHaveBeenCalledWith(AREQUIPA.lat, AREQUIPA.lon, { refresh: false })
    expect(result.current.error).toBeNull()
  })

  it('asks the server to bypass its caches on retry and on a fresh position', async () => {
    mockedFetch.mockResolvedValue(makeRisk())
    const { result, rerender } = renderHook(({ c, n }) => useRisk(c, n), {
      initialProps: { c: AREQUIPA, n: 0 },
    })
    await waitFor(() => expect(result.current.data).not.toBeNull())
    expect(mockedFetch).toHaveBeenLastCalledWith(AREQUIPA.lat, AREQUIPA.lon, { refresh: false })

    // Same coordinates, new nonce: the user pressed Update location.
    rerender({ c: { ...AREQUIPA }, n: 1 })
    await waitFor(() => expect(mockedFetch).toHaveBeenCalledTimes(2))
    expect(mockedFetch).toHaveBeenLastCalledWith(AREQUIPA.lat, AREQUIPA.lon, { refresh: true })

    act(() => result.current.retry())
    await waitFor(() => expect(mockedFetch).toHaveBeenCalledTimes(3))
    expect(mockedFetch).toHaveBeenLastCalledWith(AREQUIPA.lat, AREQUIPA.lon, { refresh: true })
  })

  it('exposes an error and no data when the request fails (never a fake calm)', async () => {
    mockedFetch.mockRejectedValue(new ApiError(503, 'Risk engine unavailable'))
    const { result } = renderHook(() => useRisk(AREQUIPA))
    await waitFor(() => expect(result.current.error).toBe('503 Risk engine unavailable'))
    expect(result.current.data).toBeNull()
  })

  it('retry fetches again after a failure', async () => {
    mockedFetch.mockRejectedValueOnce(new ApiError(503, 'down')).mockResolvedValue(makeRisk())
    const { result } = renderHook(() => useRisk(AREQUIPA))
    await waitFor(() => expect(result.current.error).not.toBeNull())

    act(() => result.current.retry())
    await waitFor(() => expect(result.current.data).not.toBeNull())
    expect(result.current.error).toBeNull()
  })

  it('flags a rise when the level goes up in the same area', async () => {
    mockedFetch
      .mockResolvedValueOnce(makeRisk({ overall_level: 1 }))
      .mockResolvedValueOnce(makeRisk({ overall_level: 3 }))
    const { result, rerender } = renderHook(({ c }) => useRisk(c), {
      initialProps: { c: AREQUIPA },
    })
    await waitFor(() => expect(result.current.data?.overall_level).toBe(1))
    expect(result.current.risenTo).toBeNull()

    rerender({ c: NEARBY })
    await waitFor(() => expect(result.current.risenTo).toBe(3))

    act(() => result.current.dismissRise())
    expect(result.current.risenTo).toBeNull()
  })

  it('does not flag a rise when the level drops or stays', async () => {
    mockedFetch
      .mockResolvedValueOnce(makeRisk({ overall_level: 3 }))
      .mockResolvedValueOnce(makeRisk({ overall_level: 2 }))
    const { result, rerender } = renderHook(({ c }) => useRisk(c), {
      initialProps: { c: AREQUIPA },
    })
    await waitFor(() => expect(result.current.data?.overall_level).toBe(3))
    rerender({ c: NEARBY })
    await waitFor(() => expect(result.current.data?.overall_level).toBe(2))
    expect(result.current.risenTo).toBeNull()
  })

  it('does not flag a rise when the user switched to a far-away city', async () => {
    const miami = makeRisk({
      overall_level: 4,
      location: { lat: MIAMI.lat, lon: MIAMI.lon, country_code: 'US', region: null, city: 'Miami' },
    })
    mockedFetch
      .mockResolvedValueOnce(makeRisk({ overall_level: 0 }))
      .mockResolvedValueOnce(miami)
    const { result, rerender } = renderHook(({ c }) => useRisk(c), {
      initialProps: { c: AREQUIPA },
    })
    await waitFor(() => expect(result.current.data?.overall_level).toBe(0))
    rerender({ c: MIAMI })
    await waitFor(() => expect(result.current.data?.overall_level).toBe(4))
    expect(result.current.risenTo).toBeNull()
  })

  it('ignores a stale response that arrives after a newer request', async () => {
    let resolveFirst: (value: ReturnType<typeof makeRisk>) => void = () => {}
    mockedFetch
      .mockImplementationOnce(() => new Promise((resolve) => (resolveFirst = resolve)))
      .mockResolvedValueOnce(makeRisk({ overall_level: 2 }))
    const { result, rerender } = renderHook(({ c }) => useRisk(c), {
      initialProps: { c: AREQUIPA },
    })
    rerender({ c: NEARBY })
    await waitFor(() => expect(result.current.data?.overall_level).toBe(2))

    await act(async () => resolveFirst(makeRisk({ overall_level: 4 })))
    expect(result.current.data?.overall_level).toBe(2)
  })
})

describe('describeError', () => {
  it('prefixes HTTP errors with the status', () => {
    expect(describeError(new ApiError(404, 'Not Found'))).toBe('404 Not Found')
  })

  it('shows only the message for an unreachable server', () => {
    expect(describeError(new ApiError(0, 'Failed to fetch'))).toBe('Failed to fetch')
  })

  it('handles non-Error values', () => {
    expect(describeError('boom')).toBe('Unknown error')
  })
})
