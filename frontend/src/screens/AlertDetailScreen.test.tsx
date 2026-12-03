import { screen } from '@testing-library/react'
import { Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, fetchRecommendations } from '../api/client'
import { saveRisk } from '../lib/riskStore'
import { makeAlert, makeRisk, renderWithProviders } from '../test/utils'
import { AlertDetailScreen } from './AlertDetailScreen'

vi.mock('../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/client')>()),
  fetchRecommendations: vi.fn(),
}))

const mockedRecs = vi.mocked(fetchRecommendations)

const RECS = {
  hazard: 'huayco',
  country: 'PE',
  before: ['Know your evacuation route.'],
  during: ['Move away from ravines.'],
  after: ['Wait for the all-clear.'],
  source: 'INDECI',
}

function renderDetail(alertId: string, state?: unknown) {
  return renderWithProviders(
    <Routes>
      <Route path="/alert/:id" element={<AlertDetailScreen />} />
      <Route path="/" element={<p>main screen</p>} />
    </Routes>,
    [{ pathname: `/alert/${encodeURIComponent(alertId)}`, state }],
  )
}

beforeEach(() => {
  mockedRecs.mockReset()
})

describe('<AlertDetailScreen>', () => {
  it('shows description, area, source link and a back link', async () => {
    mockedRecs.mockResolvedValue(RECS)
    const alert = makeAlert()
    renderDetail(alert.id, { alert, country: 'PE' })

    expect(await screen.findByText(alert.description)).toBeInTheDocument()
    expect(screen.getByText('AREQUIPA / AREQUIPA / CAYMA')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'https://www.senamhi.gob.pe/' })).toHaveAttribute(
      'href',
      'https://www.senamhi.gob.pe/',
    )
    expect(screen.getByRole('link', { name: '← Back' })).toHaveAttribute('href', '/')
    expect(screen.getByTestId('risk-badge')).toHaveAttribute('data-level', '3')
  })

  it('renders Before / During / After with the source below', async () => {
    mockedRecs.mockResolvedValue(RECS)
    const alert = makeAlert()
    renderDetail(alert.id, { alert, country: 'PE' })

    const recs = await screen.findByTestId('recommendations')
    expect(recs).toHaveTextContent('Before')
    expect(recs).toHaveTextContent('Know your evacuation route.')
    expect(recs).toHaveTextContent('During')
    expect(recs).toHaveTextContent('After')
    expect(recs).toHaveTextContent('Source: INDECI')
    expect(mockedRecs).toHaveBeenCalledWith('huayco', 'PE')
  })

  it('shows the official advice before the recommendations', async () => {
    mockedRecs.mockResolvedValue(RECS)
    const alert = makeAlert()
    renderDetail(alert.id, { alert, country: 'PE' })

    const official = await screen.findByTestId('official-advice')
    const recs = await screen.findByTestId('recommendations')
    expect(official).toHaveTextContent('Official advice')
    expect(official).toHaveTextContent(alert.official_recommendation as string)
    expect(official.compareDocumentPosition(recs) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('omits the official advice block when the alert has none', async () => {
    mockedRecs.mockResolvedValue(RECS)
    const alert = makeAlert({ official_recommendation: null })
    renderDetail(alert.id, { alert, country: 'PE' })
    await screen.findByTestId('recommendations')
    expect(screen.queryByTestId('official-advice')).not.toBeInTheDocument()
  })

  it('shows a friendly message (no crash) when recommendations return 404', async () => {
    mockedRecs.mockRejectedValue(new ApiError(404, 'No recommendations found'))
    const alert = makeAlert()
    renderDetail(alert.id, { alert, country: 'PE' })
    expect(await screen.findByTestId('no-recs')).toHaveTextContent(
      'No recommendations available for this hazard',
    )
  })

  it('shows the error for non-404 failures instead of pretending there is no data', async () => {
    mockedRecs.mockRejectedValue(new ApiError(503, 'Data source unavailable'))
    const alert = makeAlert()
    renderDetail(alert.id, { alert, country: 'PE' })
    expect(await screen.findByRole('alert')).toHaveTextContent('503 Data source unavailable')
    expect(screen.queryByTestId('no-recs')).not.toBeInTheDocument()
  })

  it('reuses the recommendations already inside the stored risk response', async () => {
    const risk = makeRisk()
    saveRisk(risk)
    const alert = risk.alerts[0]
    renderDetail(alert.id, { alert, country: 'PE' })

    expect(await screen.findByTestId('recommendations')).toHaveTextContent('INDECI')
    expect(mockedRecs).not.toHaveBeenCalled()
  })

  it('recovers the alert from storage after a reload (no router state)', async () => {
    const risk = makeRisk()
    saveRisk(risk)
    renderDetail(risk.alerts[0].id)
    expect(await screen.findByText(risk.alerts[0].description)).toBeInTheDocument()
  })

  it('handles alert ids with colons (NWS style)', async () => {
    mockedRecs.mockResolvedValue({ ...RECS, hazard: 'inundacion', country: 'US' })
    const alert = makeAlert({ id: 'urn:oid:2.49.0.1.840.0.abc123', hazard: 'inundacion' })
    renderDetail(alert.id, { alert, country: 'US' })
    expect(await screen.findByText(alert.description)).toBeInTheDocument()
  })

  it('explains when the alert no longer exists', async () => {
    renderDetail('missing-id')
    expect(await screen.findByRole('alert')).toHaveTextContent('no longer available')
    expect(screen.getByRole('link', { name: '← Back' })).toBeInTheDocument()
  })

  it('shows official Spanish text untranslated even in English', async () => {
    mockedRecs.mockResolvedValue(RECS)
    const alert = makeAlert({ description: 'Texto oficial de SENAMHI.' })
    renderDetail(alert.id, { alert, country: 'PE' })
    expect(await screen.findByText('Texto oficial de SENAMHI.')).toBeInTheDocument()
  })
})

describe('<AlertDetailScreen> honest data', () => {
  it('says the period and probability are not available when the source gives none', async () => {
    mockedRecs.mockResolvedValue(RECS)
    const alert = makeAlert({ starts_at: null, ends_at: null, probability_percent: null })
    renderDetail(alert.id, { alert, country: 'PE' })
    expect(await screen.findByTestId('detail-period')).toHaveTextContent(
      'Period not provided by the source',
    )
    expect(screen.getByTestId('detail-probability')).toHaveTextContent('Probability not available')
  })

  it('shows intensity separately from the risk level for estimated alerts', async () => {
    mockedRecs.mockResolvedValue(RECS)
    const alert = makeAlert({ kind: 'estimated', level: 2, intensity: 'high', probability_percent: 60 })
    renderDetail(alert.id, { alert, country: 'PE' })
    expect(await screen.findByTestId('detail-intensity')).toHaveTextContent('Intensity: High')
    expect(screen.getByTestId('risk-badge')).toHaveAttribute('data-level', '2')
    expect(screen.getByTestId('detail-probability')).toHaveTextContent('60%')
  })

  it('describes a regional alert by distance', async () => {
    mockedRecs.mockResolvedValue(RECS)
    const alert = makeAlert({ scope: 'regional', distance_km: 120 })
    renderDetail(alert.id, { alert, country: 'PE' })
    expect(await screen.findByTestId('detail-scope')).toHaveTextContent('Regional event, 120 km')
  })
})
