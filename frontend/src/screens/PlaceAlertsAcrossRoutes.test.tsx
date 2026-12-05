// Regression (M7): saved-place notices keep working while the user is on another screen.
import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchPushConfig, fetchRecommendations, fetchRisk } from '../api/client'
import App from '../App'
import { WATCH_INTERVAL_MS } from '../hooks/usePlaceWatcher'
import { buildDemoRisk, demoParams } from '../lib/demo'
import { LEVELS_KEY, getReference, loadNotices } from '../lib/placeLevels'
import { PLACES_KEY, type SavedPlace } from '../lib/places'
import { makeAlert, makeRisk, mockGeolocation, renderWithProviders } from '../test/utils'
import type { Level, RiskResponse } from '../types/api'

vi.mock('../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/client')>()),
  fetchRisk: vi.fn(),
  fetchRecommendations: vi.fn(),
  fetchPushConfig: vi.fn(),
}))

const mockedRisk = vi.mocked(fetchRisk)

const AREQUIPA: SavedPlace = {
  id: 'PE:-16.41:-71.54',
  name: 'Arequipa',
  region: 'Arequipa',
  country_code: 'PE',
  lat: -16.409,
  lon: -71.537,
  saved_at: '2026-12-04T12:00:00.000Z',
}

/** The level the (fake) backend reports for Arequipa right now. */
let level: Level = 1

function answer(l: Level): RiskResponse {
  const base = makeRisk()
  base.overall_level = l
  base.sources_status = [
    { source: 'senamhi', ok: true, error: null },
    { source: 'open_meteo', ok: true, error: null },
  ]
  base.alerts = l > 0 ? [makeAlert({ id: `alert-${l}`, level: l, official_recommendation: null })] : []
  return base
}

const arequipaCalls = () =>
  mockedRisk.mock.calls.filter(([lat, lon]) => lat === AREQUIPA.lat && lon === AREQUIPA.lon).length

let user: ReturnType<typeof userEvent.setup>

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
  level = 1
  mockedRisk.mockReset().mockImplementation(async () => answer(level))
  vi.mocked(fetchRecommendations).mockReset().mockRejectedValue(new Error('not needed'))
  vi.mocked(fetchPushConfig).mockReset().mockResolvedValue({ enabled: false, public_key: null })
  window.history.pushState({}, '', '/')
  mockGeolocation('ok')
})

afterEach(() => {
  mockGeolocation('none')
  vi.useRealTimers()
})

const seed = () => window.localStorage.setItem(PLACES_KEY, JSON.stringify([AREQUIPA]))
const tenMinutes = () => vi.advanceTimersByTimeAsync(WATCH_INTERVAL_MS)

async function startOnDashboard() {
  renderWithProviders(<App />)
  await waitFor(() => expect(getReference(AREQUIPA.id)).toBe(1))
}

describe('notices on screens other than the dashboard', () => {
  it('saved on the dashboard, rise while reading the alert detail: ONE notice there, then open the place', async () => {
    renderWithProviders(<App />)
    await user.click(await screen.findByTestId('save-place')) // save from the existing flow
    await waitFor(() => expect(getReference(AREQUIPA.id)).toBe(1)) // first valid reading = reference

    await user.click(await screen.findByTestId('priority-read-all'))
    expect(await screen.findByTestId('alert-kind-note')).toBeInTheDocument()
    expect(screen.queryByTestId('location-bar')).not.toBeInTheDocument() // the dashboard is gone
    const beforeRise = arequipaCalls()

    level = 3
    await tenMinutes()

    const notice = await screen.findByTestId('place-notice')
    expect(notice).toHaveTextContent('Arequipa: the risk level rose from 1 · Watchful to 3 · Danger.')
    expect(screen.getAllByTestId('place-notice')).toHaveLength(1)
    expect(screen.getByTestId('alert-kind-note')).toBeInTheDocument() // still on the detail
    expect(arequipaCalls()).toBe(beforeRise + 1) // one query for the visible place, not one per screen

    // Another interval at the same level: still one notice.
    await tenMinutes()
    expect(screen.getAllByTestId('place-notice')).toHaveLength(1)
    expect(loadNotices()).toHaveLength(1)

    // Open the place from the notice: back on the dashboard with that place, notice closed.
    await user.click(within(screen.getByTestId('place-notice')).getByTestId('place-notice-open'))
    expect(await screen.findByTestId('location-bar')).toHaveTextContent('Arequipa')
    expect(screen.queryByTestId('place-notice')).not.toBeInTheDocument()
    await waitFor(() => expect(mockedRisk).toHaveBeenLastCalledWith(AREQUIPA.lat, AREQUIPA.lon, { refresh: false }))
  })

  it('rise while on /scenes: ONE notice, in the active language, without going back', async () => {
    seed()
    await startOnDashboard()
    await user.click(screen.getByRole('link', { name: /See every risk level/ }))
    expect(await screen.findByRole('link', { name: /Back to my alerts/ })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Español' }))
    level = 2
    await tenMinutes()

    const notice = await screen.findByTestId('place-notice')
    expect(notice).toHaveTextContent('Arequipa: el nivel de riesgo subió de 1 · Atento a 2 · Precaución.')
    expect(screen.getAllByTestId('place-notice')).toHaveLength(1)
    expect(within(notice).getByRole('button', { name: 'Abrir este lugar' })).toBeInTheDocument()
    expect(within(notice).getByRole('button', { name: 'Cerrar' })).toBeInTheDocument()
    expect(screen.queryByTestId('location-bar')).not.toBeInTheDocument()

    // Dismiss from /scenes.
    await user.click(within(notice).getByRole('button', { name: 'Cerrar' }))
    expect(screen.queryByTestId('place-notice')).not.toBeInTheDocument()
  })

  it('a notice created on another route can be opened from there and it opens that place', async () => {
    seed()
    renderWithProviders(<App />, ['/scenes'])
    // Not on the dashboard: the watcher reads the saved place itself (first reading = reference).
    await waitFor(() => expect(getReference(AREQUIPA.id)).toBe(1))
    expect(arequipaCalls()).toBe(1)
    level = 4
    await tenMinutes()
    const notice = await screen.findByTestId('place-notice')
    expect(notice).toHaveTextContent('rose from 1 · Watchful to 4 · Extreme')
    await user.click(within(notice).getByTestId('place-notice-open'))
    expect(await screen.findByTestId('location-bar')).toHaveTextContent('Arequipa')
  })

  it('going back and forth or returning to the tab does not repeat queries or notices', async () => {
    seed()
    await startOnDashboard()
    expect(arequipaCalls()).toBe(1) // the dashboard's own query, reused for the saved place

    for (let i = 0; i < 3; i += 1) {
      await user.click(await screen.findByTestId('priority-read-all'))
      await screen.findByTestId('alert-kind-note')
      document.dispatchEvent(new Event('visibilitychange'))
      await user.click(screen.getAllByRole('link', { name: '← Back' })[0])
      await screen.findByTestId('location-bar')
    }
    await vi.advanceTimersByTimeAsync(60_000)

    // Only the dashboard re-reads its place when it mounts again (3 times); the watcher, which
    // runs in the shell for the whole time, did not query it on any screen change.
    expect(arequipaCalls()).toBe(1 + 3)
    expect(screen.queryByTestId('place-notice')).not.toBeInTheDocument()
  })
})

describe('demo mode never creates notices', () => {
  it('a simulated level 4 on the dashboard and on its detail changes nothing', async () => {
    seed()
    window.localStorage.setItem(LEVELS_KEY, JSON.stringify({ [AREQUIPA.id]: { level: 1, at: 'x' } }))
    const query = '?demo=huayco&level=4'
    window.history.pushState({}, '', `/${query}`)
    mockedRisk.mockImplementation(async () => buildDemoRisk(demoParams(query)!, null))

    renderWithProviders(<App />, [{ pathname: '/', search: query }])
    await screen.findByTestId('priority-alert')
    await vi.advanceTimersByTimeAsync(1000)
    const dashboardCalls = mockedRisk.mock.calls.length // the dashboard's own (simulated) answer
    await user.click(screen.getByTestId('priority-read-all'))
    await screen.findByTestId('alert-kind-note')
    await tenMinutes()
    await tenMinutes()

    expect(screen.queryByTestId('place-notice')).not.toBeInTheDocument()
    expect(loadNotices()).toEqual([])
    expect(getReference(AREQUIPA.id)).toBe(1) // the real reference is untouched
    expect(mockedRisk).toHaveBeenCalledTimes(dashboardCalls) // nothing was monitored in demo mode
  })
})
