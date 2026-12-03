import { screen, waitFor } from '@testing-library/react'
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
    expect(screen.getAllByTestId('alert-card')).toHaveLength(2)
    expect(mockedFetch).toHaveBeenCalledWith(AREQUIPA.lat, AREQUIPA.lon)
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
    it('appears at level 3 after the badge and before the alert list', async () => {
      mockedFetch.mockResolvedValue(makeRisk({ overall_level: 3 }))
      renderWithProviders(<MainScreen />)

      const whatToDo = await screen.findByTestId('what-to-do')
      const badge = screen.getByTestId('risk-badge')
      const firstCard = screen.getAllByTestId('alert-card')[0]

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
    expect(screen.getAllByTestId('alert-card')).toHaveLength(2)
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

      await waitFor(() => expect(mockedFetch).toHaveBeenCalledWith(25.77, -80.19))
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

  it('prefers the highest level', () => {
    const low = makeAlert({ id: 'a', level: 2 })
    const high = makeAlert({ id: 'b', level: 4 })
    expect(pickTopAlert([low, high])?.id).toBe('b')
  })

  it('prefers an official alert on a tie', () => {
    const estimated = makeAlert({ id: 'a', level: 3, kind: 'estimated' })
    const official = makeAlert({ id: 'b', level: 3, kind: 'official' })
    expect(pickTopAlert([estimated, official])?.id).toBe('b')
  })
})
