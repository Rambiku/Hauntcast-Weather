import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, fetchRisk, searchCities } from '../api/client'
import { AREQUIPA, makeAlert, makeRisk, mockGeolocation, renderWithProviders } from '../test/utils'
import { pickTopAlert } from '../lib/alerts'
import { MainScreen } from './MainScreen'

vi.mock('../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/client')>()),
  fetchRisk: vi.fn(),
  searchCities: vi.fn(),
}))

const mockedFetch = vi.mocked(fetchRisk)
const mockedSearch = vi.mocked(searchCities)

beforeEach(() => {
  mockedFetch.mockReset()
  mockedSearch.mockReset()
  mockGeolocation('ok')
})

afterEach(() => {
  mockGeolocation('none')
})

describe('<MainScreen>', () => {
  it('shows a spinner while the first request is in flight', () => {
    mockedFetch.mockReturnValue(new Promise(() => {}))
    renderWithProviders(<MainScreen />)
    expect(screen.getByRole('status')).toHaveTextContent('Loading risk')
  })

  it('renders location, badge and alerts for a successful response', async () => {
    mockedFetch.mockResolvedValue(makeRisk())
    renderWithProviders(<MainScreen />)

    expect(await screen.findByTestId('location-name')).toHaveTextContent('Arequipa, Peru')
    expect(screen.getByTestId('risk-badge')).toHaveAttribute('data-level', '3')
    // The first alert is featured; the rest are compact cards.
    expect(screen.getByTestId('priority-alert')).toHaveTextContent('Debris flows')
    expect(screen.getAllByTestId('alert-card')).toHaveLength(1)
    // The risk card says which hazard it is and lists the other possible ones.
    const riskCard = screen.getByTestId('risk-badge').closest('section')!
    expect(within(riskCard).getByTestId('risk-main')).toHaveTextContent('Debris flows')
    expect(within(riskCard).getByRole('heading', { name: 'Other possible risks' })).toBeInTheDocument()
    expect(within(riskCard).getAllByTestId('alert-card')).toHaveLength(1)
    expect(mockedFetch).toHaveBeenCalledWith(AREQUIPA.lat, AREQUIPA.lon, { refresh: false })
  })

  it('shows the country name in the selected language, not the ISO code', async () => {
    window.localStorage.setItem('hauntcast.lang', 'es')
    mockedFetch.mockResolvedValue(makeRisk())
    renderWithProviders(<MainScreen />)
    const name = await screen.findByTestId('location-name')
    expect(name).toHaveTextContent('Arequipa, Perú')
    expect(name).not.toHaveTextContent(/\bPE\b/)
  })

  it('falls back to the ISO code when the country name cannot be resolved', async () => {
    const risk = makeRisk()
    risk.location.country_code = 'XYZ'
    mockedFetch.mockResolvedValue(risk)
    renderWithProviders(<MainScreen />)
    expect(await screen.findByTestId('location-name')).toHaveTextContent('Arequipa, XYZ')
  })

  describe('"What to do now"', () => {
    it('appears at level 3 after the badge and before the featured alert', async () => {
      mockedFetch.mockResolvedValue(makeRisk({ overall_level: 3 }))
      renderWithProviders(<MainScreen />)

      const whatToDo = await screen.findByTestId('what-to-do')
      const badge = screen.getByTestId('risk-badge')
      const firstCard = screen.getByTestId('priority-alert')

      expect(badge.compareDocumentPosition(whatToDo) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
      expect(
        whatToDo.compareDocumentPosition(firstCard) & Node.DOCUMENT_POSITION_FOLLOWING,
      ).toBeTruthy()
    })

    it('puts the official advice before our own actions', async () => {
      mockedFetch.mockResolvedValue(makeRisk({ overall_level: 3 }))
      renderWithProviders(<MainScreen />)

      const block = await screen.findByTestId('what-to-do')
      const text = block.textContent ?? ''
      const officialAt = text.indexOf('Estar atentos a la información oficial')
      const ownAt = text.indexOf('Move away immediately from ravines')
      expect(officialAt).toBeGreaterThanOrEqual(0)
      expect(ownAt).toBeGreaterThan(officialAt)
      expect(block).toHaveTextContent('Source: INDECI')
    })

    it('is shown at level 4', async () => {
      mockedFetch.mockResolvedValue(makeRisk({ overall_level: 4 }))
      renderWithProviders(<MainScreen />)
      expect(await screen.findByTestId('what-to-do')).toBeInTheDocument()
    })

    it('is hidden below level 3', async () => {
      mockedFetch.mockResolvedValue(makeRisk({ overall_level: 2 }))
      renderWithProviders(<MainScreen />)
      await screen.findByTestId('risk-badge')
      expect(screen.queryByTestId('what-to-do')).not.toBeInTheDocument()
    })
  })

  describe('errors (never a fake calm)', () => {
    it('shows the error with status and a retry button, and no risk level', async () => {
      mockedFetch.mockRejectedValue(new ApiError(503, 'Risk engine unavailable'))
      renderWithProviders(<MainScreen />)

      const error = await screen.findByTestId('error-state')
      expect(error).toHaveTextContent('503 Risk engine unavailable')
      expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument()
      expect(screen.queryByTestId('risk-badge')).not.toBeInTheDocument()
      expect(screen.queryByTestId('calm-state')).not.toBeInTheDocument()
    })

    it('retries when the button is pressed', async () => {
      mockedFetch.mockRejectedValueOnce(new ApiError(0, 'Failed to fetch'))
      mockedFetch.mockResolvedValue(makeRisk())
      renderWithProviders(<MainScreen />)

      await userEvent.click(await screen.findByRole('button', { name: 'Retry' }))
      expect(await screen.findByTestId('risk-badge')).toBeInTheDocument()
      expect(mockedFetch).toHaveBeenCalledTimes(2)
    })
  })

  describe('calm state', () => {
    it('is shown at level 0 with no alerts and every source ok', async () => {
      mockedFetch.mockResolvedValue(
        makeRisk({
          overall_level: 0,
          alerts: [],
          sources_status: [{ source: 'open_meteo', ok: true, error: null }],
        }),
      )
      renderWithProviders(<MainScreen />)
      const calm = await screen.findByTestId('calm-state')
      expect(calm).toHaveTextContent('No active alerts')
      expect(calm).not.toHaveTextContent(/graveyard|cementerio/i)
      expect(screen.queryByTestId('source-warning')).not.toBeInTheDocument()
    })

    it('is NOT shown when level is 0 but a source failed', async () => {
      mockedFetch.mockResolvedValue(
        makeRisk({
          overall_level: 0,
          alerts: [],
          sources_status: [
            { source: 'open_meteo', ok: true, error: null },
            { source: 'senamhi', ok: false, error: 'timeout' },
          ],
        }),
      )
      renderWithProviders(<MainScreen />)
      await screen.findByTestId('risk-badge')
      expect(screen.queryByTestId('calm-state')).not.toBeInTheDocument()
      expect(screen.getByTestId('source-warning')).toHaveTextContent('senamhi: unavailable')
    })
  })

  it('warns about failed sources without hiding the alerts', async () => {
    mockedFetch.mockResolvedValue(makeRisk())
    renderWithProviders(<MainScreen />)
    const warning = await screen.findByTestId('source-warning')
    expect(warning).toHaveTextContent('Data may be incomplete')
    expect(warning).toHaveTextContent('usgs: unavailable')
    expect(screen.getByTestId('priority-alert')).toBeInTheDocument()
    expect(screen.getAllByTestId('alert-card')).toHaveLength(1)
  })

  it('lists emergency numbers as phone links', async () => {
    mockedFetch.mockResolvedValue(makeRisk())
    renderWithProviders(<MainScreen />)
    const link = await screen.findByRole('link', { name: '116' })
    expect(link).toHaveAttribute('href', 'tel:116')
  })

  describe('without location permission', () => {
    beforeEach(() => mockGeolocation('denied'))

    it('offers city search with an explanation instead of querying risk', async () => {
      renderWithProviders(<MainScreen />)
      expect(await screen.findByRole('heading', { name: 'Search for a city' })).toBeInTheDocument()
      expect(screen.getByText(/Location access is off/)).toBeInTheDocument()
      expect(mockedFetch).not.toHaveBeenCalled()
    })

    it('loads the risk of the city the user picks', async () => {
      mockedSearch.mockResolvedValue([
        { name: 'Miami', region: 'Florida', country_code: 'US', lat: 25.77, lon: -80.19 },
      ])
      mockedFetch.mockResolvedValue(makeRisk())
      renderWithProviders(<MainScreen />)

      await userEvent.type(await screen.findByRole('textbox'), 'Miami')
      await userEvent.click(screen.getByRole('button', { name: 'Search' }))
      // Search results show the readable country name, not the ISO code.
      const result = await screen.findByRole('button', { name: 'Miami, Florida (United States)' })
      await userEvent.click(result)

      await waitFor(() => expect(mockedFetch).toHaveBeenCalledWith(25.77, -80.19, { refresh: false }))
      expect(await screen.findByTestId('risk-badge')).toBeInTheDocument()
    })

    it('shows a message when city search fails', async () => {
      mockedSearch.mockRejectedValue(new ApiError(503, 'City search unavailable'))
      renderWithProviders(<MainScreen />)
      await userEvent.type(await screen.findByRole('textbox'), 'Lima')
      await userEvent.click(screen.getByRole('button', { name: 'Search' }))
      expect(await screen.findByText(/City search is unavailable/)).toBeInTheDocument()
    })
  })

  it('shows the level-rise banner and lets the user dismiss it', async () => {
    // Re-render with a rising level through a manual city change in the same area.
    mockedSearch.mockResolvedValue([
      { name: 'Cayma', region: 'Arequipa', country_code: 'PE', lat: -16.38, lon: -71.55 },
    ])
    mockedFetch
      .mockResolvedValueOnce(makeRisk({ overall_level: 1 }))
      .mockResolvedValueOnce(makeRisk({ overall_level: 4 }))
    renderWithProviders(<MainScreen />)
    await screen.findByTestId('risk-badge')

    await userEvent.click(screen.getByText('Search for a city', { selector: 'summary' }))
    await userEvent.type(screen.getByRole('textbox'), 'Cayma')
    await userEvent.click(screen.getByRole('button', { name: 'Search' }))
    await userEvent.click(await screen.findByRole('button', { name: /Cayma/ }))

    const banner = await screen.findByTestId('rise-banner')
    expect(banner).toHaveTextContent('Risk level has risen to 4')
    await userEvent.click(screen.getByRole('button', { name: 'Dismiss' }))
    expect(screen.queryByTestId('rise-banner')).not.toBeInTheDocument()
  })
})

describe('pickTopAlert', () => {
  it('returns null for no alerts', () => {
    expect(pickTopAlert([])).toBeNull()
  })

  it('keeps the backend order: the first alert is the featured one', () => {
    const first = makeAlert({ id: 'a', level: 2 })
    const second = makeAlert({ id: 'b', level: 4 })
    expect(pickTopAlert([first, second])?.id).toBe('a')
  })
})

describe('weather-first home', () => {
  it('shows location, then current weather, before any alert', async () => {
    mockedFetch.mockResolvedValue(makeRisk())
    renderWithProviders(<MainScreen />)

    const bar = await screen.findByTestId('location-bar')
    const weather = screen.getByTestId('weather-card')
    const priority = screen.getByTestId('priority-alert')
    expect(bar.compareDocumentPosition(weather) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(weather.compareDocumentPosition(priority) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()

    expect(screen.getByTestId('weather-temp')).toHaveTextContent('17 °C')
    expect(screen.getByTestId('weather-condition')).toHaveTextContent('Partly cloudy')
    expect(weather).toHaveTextContent(/Max\s*24 °C/)
    expect(weather).toHaveTextContent(/Min\s*8 °C/)
    expect(weather).toHaveTextContent(/Wind\s*12 km\/h/)
    expect(weather).toHaveTextContent(/Humidity\s*38 %/)
    // The measurement time is secondary text, not a phenomenon time.
    expect(weather).toHaveTextContent(/Measured/)
  })

  it('says weather is unavailable instead of inventing values', async () => {
    const risk = makeRisk()
    risk.current_weather = {
      ...risk.current_weather,
      status: 'unavailable',
      temperature_c: null,
      weather_code: null,
      error: 'timeout',
    }
    mockedFetch.mockResolvedValue(risk)
    renderWithProviders(<MainScreen />)
    expect(await screen.findByTestId('weather-unavailable')).toHaveTextContent(
      'Current weather is not available',
    )
    expect(screen.queryByTestId('weather-temp')).not.toBeInTheDocument()
  })

  it('shows an explicit insufficient-data state, not calm, when no alerts and a source failed', async () => {
    mockedFetch.mockResolvedValue(
      makeRisk({
        overall_level: 0,
        alerts: [],
        sources_status: [{ source: 'senamhi', ok: false, error: 'timeout' }],
      }),
    )
    renderWithProviders(<MainScreen />)
    expect(await screen.findByTestId('insufficient-state')).toHaveTextContent('Not enough data')
    expect(screen.queryByTestId('calm-state')).not.toBeInTheDocument()
  })
})

describe('featured alert', () => {
  it('shows unknown period and unavailable probability for an official alert without them', async () => {
    mockedFetch.mockResolvedValue(makeRisk())
    renderWithProviders(<MainScreen />)
    expect(await screen.findByTestId('priority-period')).toHaveTextContent(
      'Period not provided by the source',
    )
    // The risk level is never turned into a probability.
    expect(screen.getByTestId('priority-probability')).toHaveTextContent('Probability not available')
    expect(screen.getByTestId('priority-scope')).toHaveTextContent('Exact location queried')
    expect(screen.getByTestId('priority-official-advice')).toHaveTextContent(
      'Estar atentos a la información oficial',
    )
  })

  it('shows period, peak, probability and intensity for an estimated alert', async () => {
    const rain = makeRisk().alerts[1]
    mockedFetch.mockResolvedValue(makeRisk({ alerts: [rain], overall_level: 2 }))
    renderWithProviders(<MainScreen />)
    await screen.findByTestId('priority-alert')
    expect(screen.getByTestId('priority-probability')).toHaveTextContent('60%')
    expect(screen.getByTestId('priority-period')).not.toHaveTextContent('not provided')
    expect(screen.getByTestId('priority-period')).toHaveTextContent('Peak:')
    expect(screen.getByTestId('intensity-chip')).toHaveTextContent('Intensity: High')
    expect(screen.getByTestId('priority-scope')).toHaveTextContent('Area of about 11 km')
  })

  it('describes a regional event with its distance, never as at the user location', async () => {
    const quake = makeAlert({
      id: 'usgs-1',
      hazard: 'sismo',
      level: 2,
      source: 'usgs',
      starts_at: '2026-11-25T10:00:00Z',
      ends_at: null,
      scope: 'regional',
      distance_km: 187.4,
    })
    mockedFetch.mockResolvedValue(makeRisk({ alerts: [quake], overall_level: 2 }))
    renderWithProviders(<MainScreen />)
    await screen.findByTestId('priority-alert')
    expect(screen.getByTestId('priority-scope')).toHaveTextContent('Regional event, 187 km from you')
    expect(screen.getByTestId('priority-period')).toHaveTextContent('Occurred')
  })

  it('names estimated heat as high temperatures, never a heat wave', async () => {
    const heat = makeAlert({
      id: 'om-heat',
      hazard: 'ola_calor',
      kind: 'estimated',
      level: 2,
      intensity: 'high',
      starts_at: null,
    })
    mockedFetch.mockResolvedValue(makeRisk({ alerts: [heat], overall_level: 2 }))
    renderWithProviders(<MainScreen />)
    expect(await screen.findByRole('heading', { name: 'High temperatures' })).toBeInTheDocument()
    expect(screen.queryByText('Heat wave')).not.toBeInTheDocument()
  })

  it('walks through one recommendation at a time by phase', async () => {
    mockedFetch.mockResolvedValue(makeRisk())
    renderWithProviders(<MainScreen />)
    const step = await screen.findByTestId('priority-step')
    // Level 3 starts on "During".
    expect(step).toHaveTextContent('Move away immediately from ravines')
    expect(screen.getByRole('button', { name: 'Previous' })).toBeDisabled()

    await userEvent.click(screen.getByRole('button', { name: 'Next' }))
    expect(screen.getByTestId('priority-step')).toHaveTextContent('Do not attempt to cross')
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled()
    expect(screen.getByTestId('priority-recs')).toHaveTextContent('2 of 2')

    await userEvent.click(screen.getByRole('button', { name: 'Before' }))
    expect(screen.getByTestId('priority-step')).toHaveTextContent('Identify whether your home')
    expect(screen.getByRole('button', { name: 'Previous' })).toBeDisabled()
  })

  it('moves the recommendation carousel with the dots and the arrow keys', async () => {
    mockedFetch.mockResolvedValue(makeRisk())
    renderWithProviders(<MainScreen />)
    await screen.findByTestId('priority-step')

    await userEvent.click(screen.getByRole('button', { name: 'Go to recommendation 2' }))
    expect(screen.getByTestId('priority-step')).toHaveTextContent('Do not attempt to cross')
    expect(screen.getByRole('button', { name: 'Go to recommendation 2' })).toHaveAttribute('aria-current', 'step')

    screen.getByRole('group', { name: 'What to do' }).focus()
    await userEvent.keyboard('{ArrowLeft}')
    expect(screen.getByTestId('priority-step')).toHaveTextContent('Move away immediately from ravines')
  })

  it('links to the existing detail screen to read all recommendations', async () => {
    mockedFetch.mockResolvedValue(makeRisk())
    renderWithProviders(<MainScreen />)
    const link = await screen.findByRole('link', { name: 'Read all recommendations' })
    expect(link).toHaveAttribute('href', '/alert/senamhi-layer2-3f9a1c0b7d21')
  })
})

describe('location controls', () => {
  it('shows origin and device accuracy without extra precision', async () => {
    mockGeolocation('ok', { accuracy: 38 })
    mockedFetch.mockResolvedValue(makeRisk())
    renderWithProviders(<MainScreen />)
    expect(await screen.findByTestId('location-origin')).toHaveTextContent('Device location')
    expect(screen.getByTestId('location-accuracy')).toHaveTextContent('Accuracy ± 40 m')
  })

  it('requests a new position and re-queries the risk with refresh', async () => {
    const geo = mockGeolocation('ok', { fresh: { lat: -16.45, lon: -71.5, accuracy: 15 } })
    mockedFetch.mockResolvedValue(makeRisk())
    renderWithProviders(<MainScreen />)
    await userEvent.click(await screen.findByRole('button', { name: 'Update location' }))

    expect(geo.getCurrentPosition).toHaveBeenCalledTimes(1)
    expect(geo.getCurrentPosition.mock.calls[0][2]).toMatchObject({ maximumAge: 0 })
    await waitFor(() =>
      expect(mockedFetch).toHaveBeenLastCalledWith(-16.45, -71.5, { refresh: true }),
    )
    expect(await screen.findByTestId('location-accuracy')).toHaveTextContent('± 15 m')
  })

  it('refreshes the same coordinates too (server caches are bypassed)', async () => {
    mockGeolocation('ok')
    mockedFetch.mockResolvedValue(makeRisk())
    renderWithProviders(<MainScreen />)
    await userEvent.click(await screen.findByRole('button', { name: 'Update location' }))
    await waitFor(() =>
      expect(mockedFetch).toHaveBeenLastCalledWith(AREQUIPA.lat, AREQUIPA.lon, { refresh: true }),
    )
  })

  it('shows a readable error when the new position cannot be obtained', async () => {
    mockGeolocation('ok', { freshError: 1 })
    mockedFetch.mockResolvedValue(makeRisk())
    renderWithProviders(<MainScreen />)
    await userEvent.click(await screen.findByRole('button', { name: 'Update location' }))
    expect(await screen.findByTestId('location-error')).toHaveTextContent('permission was denied')
    // The previous answer stays on screen.
    expect(screen.getByTestId('risk-badge')).toBeInTheDocument()
  })

  it('offers a way back to the current location after choosing a city', async () => {
    mockGeolocation('ok')
    mockedSearch.mockResolvedValue([
      { name: 'Miami', region: 'Florida', country_code: 'US', lat: 25.77, lon: -80.19 },
    ])
    mockedFetch.mockResolvedValue(makeRisk())
    renderWithProviders(<MainScreen />)
    await screen.findByTestId('risk-badge')

    await userEvent.click(screen.getByText('Search for a city', { selector: 'summary' }))
    await userEvent.type(screen.getByRole('textbox'), 'Miami')
    await userEvent.click(screen.getByRole('button', { name: 'Search' }))
    await userEvent.click(await screen.findByRole('button', { name: /Miami/ }))

    expect(await screen.findByTestId('location-origin')).toHaveTextContent('Searched city')
    expect(screen.queryByTestId('location-accuracy')).not.toBeInTheDocument()

    await userEvent.click(screen.getByRole('button', { name: 'Back to my current location' }))
    await waitFor(() =>
      expect(mockedFetch).toHaveBeenLastCalledWith(AREQUIPA.lat, AREQUIPA.lon, { refresh: true }),
    )
    expect(await screen.findByTestId('location-origin')).toHaveTextContent('Device location')
  })
})