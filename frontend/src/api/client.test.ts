import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, USE_MOCK, fetchRecommendations, fetchRisk, searchCities } from './client'

const fetchMock = vi.fn()

function jsonResponse(body: unknown, init: { ok?: boolean; status?: number } = {}) {
  return {
    ok: init.ok ?? true,
    status: init.status ?? 200,
    statusText: 'status text',
    json: async () => body,
  }
}

beforeEach(() => {
  fetchMock.mockReset()
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('api client', () => {
  it('does not ship with the mock switched on', () => {
    expect(USE_MOCK).toBe(false)
  })

  it('fetchRisk calls /api/v1/risk with the coordinates', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ overall_level: 2 }))
    const result = await fetchRisk(-16.409, -71.537)
    expect(result).toEqual({ overall_level: 2 })
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/risk?lat=-16.409&lon=-71.537')
  })

  it('throws ApiError carrying status and the backend message on a 503', async () => {
    fetchMock.mockResolvedValue(
      jsonResponse({ error: 'Risk engine unavailable' }, { ok: false, status: 503 }),
    )
    const error = await fetchRisk(1, 2).catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 503, message: 'Risk engine unavailable' })
  })

  it('falls back to the status text when the error body is not JSON', async () => {
    fetchMock.mockResolvedValue({
      ok: false,
      status: 502,
      statusText: 'Bad Gateway',
      json: async () => {
        throw new SyntaxError('not json')
      },
    })
    await expect(fetchRisk(1, 2)).rejects.toMatchObject({ status: 502, message: 'Bad Gateway' })
  })

  it('reports an unreachable server as ApiError with status 0', async () => {
    fetchMock.mockRejectedValue(new TypeError('Failed to fetch'))
    const error = await fetchRisk(1, 2).catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 0, message: 'Failed to fetch' })
  })

  it('searchCities unwraps the results array', async () => {
    const results = [{ name: 'Lima', region: 'Lima', country_code: 'PE', lat: -12, lon: -77 }]
    fetchMock.mockResolvedValue(jsonResponse({ results }))
    await expect(searchCities('lima')).resolves.toEqual(results)
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/locations/search?q=lima')
  })

  it('fetchRecommendations passes hazard and country', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ hazard: 'huayco' }))
    await fetchRecommendations('huayco', 'PE')
    expect(fetchMock).toHaveBeenCalledWith('/api/v1/recommendations?hazard=huayco&country=PE')
  })
})
