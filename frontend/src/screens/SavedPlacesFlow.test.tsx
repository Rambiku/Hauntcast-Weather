import { act, renderHook, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  deletePush,
  fetchPushConfig,
  fetchRisk,
  registerPush,
  searchCities,
  syncPushPlaces,
} from '../api/client'
import App from '../App'
import { useSavedPlaces } from '../hooks/useSavedPlaces'
import { PLACES_KEY, PLACES_LIMIT, type SavedPlace } from '../lib/places'
import { buildDemoRisk, demoParams } from '../lib/demo'
import { getReference } from '../lib/placeLevels'
import { PUSH_KEY } from '../lib/push'
import { stubPushApis } from '../test/push'
import { makeAlert, makeRisk, mockGeolocation, renderWithProviders } from '../test/utils'
import type { HazardAlert, Level, RiskResponse, SourceStatus } from '../types/api'

vi.mock('../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/client')>()),
  fetchRisk: vi.fn(),
  searchCities: vi.fn(),
  fetchRecommendations: vi.fn(),
  fetchPushConfig: vi.fn(),
  registerPush: vi.fn(),
  syncPushPlaces: vi.fn(),
  deletePush: vi.fn(),
}))

const mockedRisk = vi.mocked(fetchRisk)
const mockedSearch = vi.mocked(searchCities)

const OK: SourceStatus[] = [
  { source: 'senamhi', ok: true, error: null },
  { source: 'open_meteo', ok: true, error: null },
]

/** A complete (no source down) answer for the place in `makeRisk()` (Arequipa). */
function risk(level: Level, sources: SourceStatus[] = OK, alerts?: HazardAlert[]): RiskResponse {
  const base = makeRisk()
  base.overall_level = level
  base.sources_status = sources
  base.alerts = alerts ?? (level > 0 ? [makeAlert({ id: `alert-${level}`, level, official_recommendation: null })] : [])
  return base
}

const AREQUIPA_PLACE: SavedPlace = {
  id: 'PE:-16.41:-71.54',
  name: 'Arequipa',
  region: 'Arequipa',
  country_code: 'PE',
  lat: -16.409,
  lon: -71.537,
  saved_at: '2026-12-04T12:00:00.000Z',
}
const MIAMI_PLACE: SavedPlace = {
  id: 'US:25.77:-80.19',
  name: 'Miami',
  region: 'Florida',
  country_code: 'US',
  lat: 25.77,
  lon: -80.19,
  saved_at: '2026-12-04T12:00:00.000Z',
}

const seed = (...places: SavedPlace[]) => window.localStorage.setItem(PLACES_KEY, JSON.stringify(places))
const stored = () => JSON.parse(window.localStorage.getItem(PLACES_KEY) ?? '[]') as SavedPlace[]

beforeEach(() => {
  mockedRisk.mockReset()
  mockedSearch.mockReset()
  vi.mocked(fetchPushConfig).mockReset().mockResolvedValue({ enabled: true, public_key: 'BEl62iUYgUivxIkv69yViEuiBIa-Ib9' })
  vi.mocked(registerPush).mockReset().mockResolvedValue({ id: 'sub-1', token: 'tok' })
  vi.mocked(syncPushPlaces).mockReset().mockResolvedValue(undefined)
  vi.mocked(deletePush).mockReset().mockResolvedValue(undefined)
  window.history.pushState({}, '', '/')
  mockGeolocation('ok')
})

afterEach(() => {
  mockGeolocation('none')
})

const renderApp = () => renderWithProviders(<App />)
const saveButton = () => screen.findByTestId('save-place')

// ---------------------------------------------------------------------------------------------
describe('saving a place (no account)', () => {
  it('saves the place in view, lists it and keeps it after a reload', async () => {
    mockedRisk.mockResolvedValue(risk(1))
    const first = renderApp()
    const button = await saveButton()
    expect(button).toHaveAttribute('aria-pressed', 'false')
    expect(screen.queryByTestId('saved-places')).not.toBeInTheDocument()

    await userEvent.click(button)

    expect(button).toHaveAttribute('aria-pressed', 'true')
    expect(button).toHaveTextContent('Remove from saved places')
    const list = await screen.findByTestId('saved-places')
    expect(within(list).getByText('Arequipa')).toBeInTheDocument()
    expect(list).toHaveTextContent('No account needed')
    expect(stored()).toMatchObject([{ id: AREQUIPA_PLACE.id, name: 'Arequipa', country_code: 'PE', lat: -16.409, lon: -71.537 }])

    // reload: a brand new render of the app reads the same device storage
    first.unmount()
    renderApp()
    expect(await screen.findByTestId('saved-places')).toHaveTextContent('Arequipa')
    expect(await saveButton()).toHaveAttribute('aria-pressed', 'true')
  })

  it('removes the place and it stays removed after a reload', async () => {
    seed(AREQUIPA_PLACE)
    mockedRisk.mockResolvedValue(risk(1))
    const first = renderApp()
    await userEvent.click(await saveButton())
    expect(stored()).toEqual([])
    expect(screen.queryByTestId('saved-places')).not.toBeInTheDocument()

    first.unmount()
    renderApp()
    expect(await saveButton()).toHaveAttribute('aria-pressed', 'false')
    expect(screen.queryByTestId('saved-places')).not.toBeInTheDocument()
  })

  it('removes a place from the list', async () => {
    seed(AREQUIPA_PLACE, MIAMI_PLACE)
    mockedRisk.mockResolvedValue(risk(1))
    renderApp()
    await userEvent.click(await screen.findByRole('button', { name: 'Remove Miami from saved places' }))
    expect(stored().map((p) => p.name)).toEqual(['Arequipa'])
    expect(screen.queryByText('Miami')).not.toBeInTheDocument()
  })

  it('never saves the same place twice', async () => {
    const { result } = renderHook(() => useSavedPlaces())
    let first: string | undefined
    let second: string | undefined
    act(() => {
      first = result.current.save(AREQUIPA_PLACE)
      second = result.current.save({ ...AREQUIPA_PLACE, name: 'Same place again' })
    })
    expect([first, second]).toEqual(['added', 'duplicate'])
    expect(result.current.places).toHaveLength(1)
    expect(stored()).toHaveLength(1)
  })

  it('saves a city chosen from the search', async () => {
    mockGeolocation('denied')
    mockedSearch.mockResolvedValue([{ name: 'Miami', region: 'Florida', country_code: 'US', lat: 25.77, lon: -80.19 }])
    const miamiRisk = risk(1)
    miamiRisk.location = { lat: 25.77, lon: -80.19, country_code: 'US', region: 'Florida', city: 'Miami' }
    mockedRisk.mockResolvedValue(miamiRisk)
    renderApp()

    await userEvent.type(await screen.findByRole('textbox'), 'Miami')
    await userEvent.click(screen.getByRole('button', { name: 'Search' }))
    await userEvent.click(await screen.findByRole('button', { name: /Miami/ }))
    await userEvent.click(await saveButton())

    expect(stored()).toMatchObject([{ id: MIAMI_PLACE.id, name: 'Miami', region: 'Florida', country_code: 'US' }])
    expect(await screen.findByTestId('saved-places')).toHaveTextContent('Miami')
  })

  it('opens a saved place', async () => {
    seed(AREQUIPA_PLACE, MIAMI_PLACE)
    mockedRisk.mockResolvedValue(risk(1))
    renderApp()
    await userEvent.click(await screen.findByRole('button', { name: 'Open Miami' }))
    await waitFor(() => expect(mockedRisk).toHaveBeenCalledWith(25.77, -80.19, { refresh: false }))
  })

  it(`stops at ${PLACES_LIMIT} places and says why`, async () => {
    const many = Array.from({ length: PLACES_LIMIT }, (_, i): SavedPlace => ({
      ...MIAMI_PLACE,
      id: `US:2${i}.00:-80.00`,
      name: `City ${i}`,
      lat: 20 + i,
      lon: -80,
    }))
    seed(...many)
    mockedRisk.mockResolvedValue(risk(1))
    renderApp()
    const button = await saveButton()
    expect(button).toBeDisabled()
    expect(await screen.findByTestId('save-limit')).toHaveTextContent(`up to ${PLACES_LIMIT} places`)
  })

  it('does not offer to save in demo mode and creates nothing there', async () => {
    seed(AREQUIPA_PLACE, MIAMI_PLACE)
    window.history.pushState({}, '', '/?demo=huayco&level=3')
    mockedRisk.mockResolvedValue(buildDemoRisk(demoParams('?demo=huayco&level=3')!, null))
    renderApp()
    await screen.findByTestId('priority-alert')
    expect(screen.queryByTestId('save-place')).not.toBeInTheDocument()
    expect(getReference(AREQUIPA_PLACE.id)).toBeNull()
    expect(screen.queryByTestId('place-notices')).not.toBeInTheDocument()
    // demo never polls the other saved places either
    expect(mockedRisk).not.toHaveBeenCalledWith(MIAMI_PLACE.lat, MIAMI_PLACE.lon)
    expect(getReference(MIAMI_PLACE.id)).toBeNull()
  })
})

// ---------------------------------------------------------------------------------------------
describe('notice when the level rises (app open)', () => {
  const update = () => userEvent.click(screen.getByRole('button', { name: 'Update location' }))

  it('first reading, equal level, rise, repeat and failure', async () => {
    seed(AREQUIPA_PLACE)
    mockedRisk.mockResolvedValueOnce(risk(1))
    renderApp()

    // first reading: reference only, no notice
    await waitFor(() => expect(getReference(AREQUIPA_PLACE.id)).toBe(1))
    expect(screen.queryByTestId('place-notice')).not.toBeInTheDocument()
    expect(await screen.findByTestId('saved-place-level')).toHaveTextContent('Last known level: 1 · Watchful')

    // same level: nothing
    mockedRisk.mockResolvedValueOnce(risk(1))
    await update()
    await waitFor(() => expect(mockedRisk).toHaveBeenCalledTimes(2))
    expect(screen.queryByTestId('place-notice')).not.toBeInTheDocument()

    // a rise: one notice with place, previous and new level, and the way to the detail
    mockedRisk.mockResolvedValueOnce(risk(3))
    await update()
    const notice = await screen.findByTestId('place-notice')
    expect(notice).toHaveTextContent('Arequipa: the risk level rose from 1 · Watchful to 3 · Danger.')
    expect(within(notice).getByTestId('place-notice-details')).toHaveAttribute('href', '/alert/alert-3')
    expect(screen.getByTestId('saved-place-level')).toHaveTextContent('3 · Danger')
    // the generic banner is not shown on top of the notice of a saved place
    expect(screen.queryByTestId('rise-banner')).not.toBeInTheDocument()

    // the same answer again (a retry): still ONE notice
    mockedRisk.mockResolvedValueOnce(risk(3))
    await update()
    await waitFor(() => expect(mockedRisk).toHaveBeenCalledTimes(4))
    expect(screen.getAllByTestId('place-notice')).toHaveLength(1)

    // a failed query: no notice, the last valid level stays
    mockedRisk.mockRejectedValueOnce(new ApiError(503, 'down'))
    await update()
    await screen.findByTestId('error-state')
    expect(screen.getAllByTestId('place-notice')).toHaveLength(1)
    expect(getReference(AREQUIPA_PLACE.id)).toBe(3)
  })

  it('a source that is down does not create or erase anything', async () => {
    seed(AREQUIPA_PLACE)
    mockedRisk.mockResolvedValueOnce(risk(0))
    renderApp()
    await waitFor(() => expect(getReference(AREQUIPA_PLACE.id)).toBe(0))

    const down: SourceStatus[] = [{ source: 'senamhi', ok: false, error: 'timeout' }, { source: 'open_meteo', ok: true, error: null }]
    mockedRisk.mockResolvedValueOnce(risk(2, down, [])) // the engine's "unknown means 2", no real alert
    await update()
    await waitFor(() => expect(mockedRisk).toHaveBeenCalledTimes(2))
    expect(screen.queryByTestId('place-notice')).not.toBeInTheDocument()
    expect(getReference(AREQUIPA_PLACE.id)).toBe(0)
    // the page still tells the user that a source failed (no fake calm)
    expect(await screen.findByTestId('source-warning')).toBeInTheDocument()
  })

  it('a place that is not saved keeps the generic rise banner', async () => {
    mockedRisk.mockResolvedValueOnce(risk(1))
    renderApp()
    await screen.findByTestId('risk-badge')
    mockedRisk.mockResolvedValueOnce(risk(4))
    await update()
    expect(await screen.findByTestId('rise-banner')).toBeInTheDocument()
    expect(screen.queryByTestId('place-notice')).not.toBeInTheDocument()
  })

  it('the notice can be dismissed, survives a reload and opens the detail', async () => {
    seed(AREQUIPA_PLACE)
    mockedRisk.mockResolvedValueOnce(risk(1))
    const first = renderApp()
    await waitFor(() => expect(getReference(AREQUIPA_PLACE.id)).toBe(1))
    mockedRisk.mockResolvedValueOnce(risk(3))
    await update()
    await screen.findByTestId('place-notice')

    first.unmount()
    mockedRisk.mockResolvedValue(risk(3))
    renderApp()
    expect(await screen.findByTestId('place-notice')).toHaveTextContent('rose from 1')
    expect(screen.getAllByTestId('place-notice')).toHaveLength(1) // reading level 3 again is not a second rise

    await userEvent.click(screen.getByTestId('place-notice-details'))
    expect(await screen.findByTestId('alert-kind-note')).toBeInTheDocument()
  })

  it('dismissing hides it for good', async () => {
    seed(AREQUIPA_PLACE)
    mockedRisk.mockResolvedValueOnce(risk(1))
    const first = renderApp()
    await waitFor(() => expect(getReference(AREQUIPA_PLACE.id)).toBe(1))
    mockedRisk.mockResolvedValueOnce(risk(2))
    await update()
    const notice = await screen.findByTestId('place-notice')
    await userEvent.click(within(notice).getByRole('button', { name: 'Dismiss' }))
    expect(screen.queryByTestId('place-notice')).not.toBeInTheDocument()
    first.unmount()
    mockedRisk.mockResolvedValue(risk(2))
    renderApp()
    await screen.findByTestId('risk-badge')
    expect(screen.queryByTestId('place-notice')).not.toBeInTheDocument()
  })

  it('removing the place clears its reference and notices', async () => {
    seed(AREQUIPA_PLACE)
    mockedRisk.mockResolvedValueOnce(risk(1))
    renderApp()
    await waitFor(() => expect(getReference(AREQUIPA_PLACE.id)).toBe(1))
    mockedRisk.mockResolvedValueOnce(risk(3))
    await update()
    await screen.findByTestId('place-notice')
    await userEvent.click(await saveButton()) // un-save the current place
    expect(getReference(AREQUIPA_PLACE.id)).toBeNull()
    expect(screen.queryByTestId('place-notice')).not.toBeInTheDocument()
  })

  it('opening the place from a saved-place deep link (?place=)', async () => {
    seed(AREQUIPA_PLACE, MIAMI_PLACE)
    window.history.pushState({}, '', `/?place=${encodeURIComponent(MIAMI_PLACE.id)}`)
    mockedRisk.mockResolvedValue(risk(1))
    renderApp()
    await waitFor(() => expect(mockedRisk).toHaveBeenCalledWith(25.77, -80.19, { refresh: false }))
  })
})

// ---------------------------------------------------------------------------------------------
describe('alerts with the app closed (Web Push) in the saved places panel', () => {
  let apis: ReturnType<typeof stubPushApis>
  afterEach(() => apis?.restore())

  async function openPanel() {
    seed(AREQUIPA_PLACE)
    mockedRisk.mockResolvedValue(risk(1))
    renderApp()
    return screen.findByTestId('push-settings')
  }

  it('says so when the browser cannot receive pushes, and the in-app flow still works', async () => {
    const panel = await openPanel() // jsdom has no PushManager
    expect(panel).toHaveAttribute('data-state', 'unsupported')
    expect(within(panel).getByTestId('push-status')).toHaveTextContent('cannot receive alerts with the app closed')
    expect(within(panel).queryByRole('button')).not.toBeInTheDocument()
    expect(await saveButton()).toBeInTheDocument()
  })

  it('shows blocked notifications without asking again', async () => {
    apis = stubPushApis({ permission: 'denied' })
    const panel = await openPanel()
    expect(panel).toHaveAttribute('data-state', 'denied')
    expect(within(panel).getByTestId('push-status')).toHaveTextContent('blocked for this site')
    expect(apis.notification.requestPermission).not.toHaveBeenCalled()
  })

  it('asks for permission only after the click, then subscribes with the saved places', async () => {
    apis = stubPushApis()
    const panel = await openPanel()
    expect(apis.notification.requestPermission).not.toHaveBeenCalled() // never on load
    await userEvent.click(await within(panel).findByRole('button', { name: 'Turn on alerts on this device' }))
    await waitFor(() => expect(panel).toHaveAttribute('data-state', 'on'))
    expect(apis.notification.requestPermission).toHaveBeenCalledTimes(1)
    expect(vi.mocked(registerPush).mock.calls[0][0].places.map((p) => p.key)).toEqual([AREQUIPA_PLACE.id])
    expect(window.localStorage.getItem(PUSH_KEY)).toContain('sub-1')
  })

  it('keeps the button when the user dismisses the prompt, and says "blocked" if they deny it', async () => {
    apis = stubPushApis({ answer: 'default' })
    const panel = await openPanel()
    await userEvent.click(await within(panel).findByRole('button', { name: 'Turn on alerts on this device' }))
    await waitFor(() => expect(panel).toHaveAttribute('data-state', 'off'))
    expect(registerPush).not.toHaveBeenCalled()

    apis.restore()
    apis = stubPushApis({ answer: 'denied' })
    await userEvent.click(await within(panel).findByRole('button', { name: 'Turn on alerts on this device' }))
    await waitFor(() => expect(panel).toHaveAttribute('data-state', 'denied'))
  })

  it('reports a server without push keys and never asks the browser for permission', async () => {
    apis = stubPushApis()
    vi.mocked(fetchPushConfig).mockResolvedValue({ enabled: false, public_key: null })
    const panel = await openPanel()
    await waitFor(() => expect(panel).toHaveAttribute('data-state', 'server-off'))
    expect(within(panel).getByTestId('push-status')).toHaveTextContent('not available right now')
    expect(within(panel).queryByRole('button')).not.toBeInTheDocument()
    expect(apis.notification.requestPermission).not.toHaveBeenCalled()
    expect(apis.serviceWorker.register).not.toHaveBeenCalled()
    expect(registerPush).not.toHaveBeenCalled()
    // the rest of M7 keeps working without Web Push
    expect(screen.getByTestId('saved-places')).toHaveTextContent('Arequipa')
    expect(await saveButton()).toHaveAttribute('aria-pressed', 'true')
  })

  it('shows no button while it is still asking the server', async () => {
    apis = stubPushApis()
    vi.mocked(fetchPushConfig).mockReturnValue(new Promise(() => {}))
    const panel = await openPanel()
    expect(panel).toHaveAttribute('data-state', 'checking')
    expect(within(panel).queryByRole('button')).not.toBeInTheDocument()
    expect(apis.notification.requestPermission).not.toHaveBeenCalled()
  })

  it('treats an unreachable backend as "not available" (no prompt, no button)', async () => {
    apis = stubPushApis()
    vi.mocked(fetchPushConfig).mockRejectedValue(new ApiError(0, 'Failed to fetch'))
    const panel = await openPanel()
    await waitFor(() => expect(panel).toHaveAttribute('data-state', 'server-off'))
    expect(within(panel).queryByRole('button')).not.toBeInTheDocument()
    expect(apis.notification.requestPermission).not.toHaveBeenCalled()
  })

  it('turns alerts off: the server and the browser forget the device', async () => {
    apis = stubPushApis({ permission: 'granted' })
    window.localStorage.setItem(PUSH_KEY, JSON.stringify({ id: 'sub-1', token: 'tok' }))
    const panel = await openPanel()
    expect(panel).toHaveAttribute('data-state', 'on')
    await userEvent.click(within(panel).getByRole('button', { name: 'Turn off alerts' }))
    await waitFor(() => expect(panel).toHaveAttribute('data-state', 'off'))
    expect(deletePush).toHaveBeenCalledWith({ id: 'sub-1', token: 'tok' })
    expect(window.localStorage.getItem(PUSH_KEY)).toBeNull()
  })

  it('keeps the server list equal to the saved places', async () => {
    apis = stubPushApis({ permission: 'granted' })
    window.localStorage.setItem(PUSH_KEY, JSON.stringify({ id: 'sub-1', token: 'tok' }))
    seed(AREQUIPA_PLACE, MIAMI_PLACE)
    mockedRisk.mockResolvedValue(risk(1))
    renderApp()
    await waitFor(() => expect(syncPushPlaces).toHaveBeenCalled())
    vi.mocked(syncPushPlaces).mockClear()
    await userEvent.click(await screen.findByRole('button', { name: 'Remove Miami from saved places' }))
    await waitFor(() => expect(syncPushPlaces).toHaveBeenCalled())
    const body = vi.mocked(syncPushPlaces).mock.calls.at(-1)![1]
    expect(body.places.map((p) => p.key)).toEqual([AREQUIPA_PLACE.id])
  })

  it('goes back to "off" when the server no longer knows the device', async () => {
    apis = stubPushApis({ permission: 'granted' })
    window.localStorage.setItem(PUSH_KEY, JSON.stringify({ id: 'sub-1', token: 'tok' }))
    vi.mocked(syncPushPlaces).mockRejectedValue(new ApiError(404, 'gone'))
    const panel = await openPanel()
    await waitFor(() => expect(panel).toHaveAttribute('data-state', 'off'))
    expect(window.localStorage.getItem(PUSH_KEY)).toBeNull()
  })

  it('the panel is in Spanish too', async () => {
    window.localStorage.setItem('hauntcast.lang', 'es')
    apis = stubPushApis()
    const panel = await openPanel()
    expect(await within(panel).findByRole('button', { name: 'Activar avisos en este dispositivo' })).toBeInTheDocument()
    expect(screen.getByTestId('saved-places')).toHaveTextContent('Lugares guardados')
  })
})
