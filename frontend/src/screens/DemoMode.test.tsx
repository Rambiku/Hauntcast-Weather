import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchRecommendations, fetchRisk } from '../api/client'
import App from '../App'
import { buildDemoRisk, demoParams, demoSearch, isSimulated } from '../lib/demo'
import { saveRisk } from '../lib/riskStore'
import { makeRisk, mockGeolocation, renderWithProviders } from '../test/utils'

vi.mock('../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/client')>()),
  fetchRisk: vi.fn(),
  fetchRecommendations: vi.fn(),
}))

const mockedRisk = vi.mocked(fetchRisk)
const mockedRecs = vi.mocked(fetchRecommendations)

const QUERY = '?demo=huayco&level=3&also=lluvia_intensa:2'
const DETAIL_ID = 'demo-huayco-3'
const huaycoRecs = () => ({ hazard: 'huayco', country: 'PE', ...makeRisk().recommendations.huayco })

/** What the client returns for /?demo=...: the simulated risk built from the URL. */
function demoRisk() {
  return buildDemoRisk(demoParams(QUERY)!, makeRisk().recommendations.huayco)
}

function setUrl(search: string) {
  window.history.pushState({}, '', `/${search}`)
}

beforeEach(() => {
  mockedRisk.mockReset()
  mockedRecs.mockReset()
  mockGeolocation('ok')
  setUrl(QUERY)
  mockedRisk.mockResolvedValue(demoRisk())
})

afterEach(() => {
  mockGeolocation('none')
  setUrl('')
})

const toSpanish = () => userEvent.click(screen.getByRole('button', { name: 'Español' }))
const toEnglish = () => userEvent.click(screen.getByRole('button', { name: 'English' }))

describe('demo helpers', () => {
  it('recognises simulated alerts by source only', () => {
    expect(isSimulated({ source: 'demo' })).toBe(true)
    expect(isSimulated({ source: 'senamhi' })).toBe(false)
    expect(isSimulated({ source: 'open_meteo' })).toBe(false)
  })

  it('keeps only the demo parameters of the URL', () => {
    expect(demoSearch('?demo=huayco&level=3&also=niebla:1&utm=x&lang=es')).toBe(
      '?demo=huayco&level=3&also=niebla%3A1',
    )
    expect(demoSearch('?demo=calm')).toBe('?demo=calm')
  })

  it('is empty outside demo mode or for an invalid demo value', () => {
    expect(demoSearch('')).toBe('')
    expect(demoSearch('?level=3')).toBe('')
    expect(demoSearch('?demo=<script>&level=3')).toBe('')
  })
})

describe('simulated alerts are labeled everywhere', () => {
  it('main card and secondary card say "Simulated", never "Official"', async () => {
    renderWithProviders(<App />)
    const main = await screen.findByTestId('priority-alert')
    expect(main.querySelector('[data-testid="alert-kind"]')).toHaveTextContent('Simulated')
    expect(main).not.toHaveTextContent('Official')
    expect(main).not.toHaveTextContent('senamhi')

    const secondary = screen.getByTestId('alert-card')
    expect(secondary.querySelector('[data-testid="alert-kind"]')).toHaveTextContent('Simulated')
    expect(secondary).not.toHaveTextContent('Official')
    expect(screen.getByTestId('demo-banner')).toBeInTheDocument()
  })

  it('says "Simulada" in Spanish and "Simulated" again in English', async () => {
    renderWithProviders(<App />)
    const main = await screen.findByTestId('priority-alert')
    await toSpanish()
    expect(main.querySelector('[data-testid="alert-kind"]')).toHaveTextContent('Simulada')
    expect(screen.getByTestId('alert-card').querySelector('[data-testid="alert-kind"]')).toHaveTextContent('Simulada')
    expect(main).toHaveTextContent('Alerta simulada (modo demo)')
    await toEnglish()
    expect(main.querySelector('[data-testid="alert-kind"]')).toHaveTextContent('Simulated')
    expect(main).toHaveTextContent('Simulated alert (demo mode)')
  })

  it('does not invent a source, a period or a scope for a simulation', async () => {
    renderWithProviders(<App />)
    const main = await screen.findByTestId('priority-alert')
    expect(screen.getByTestId('priority-period')).toHaveTextContent('Simulated: it has no real period')
    expect(main).toHaveTextContent('Demo (simulated)')
    expect(screen.queryByTestId('priority-scope')).not.toBeInTheDocument()
    expect(main).not.toHaveTextContent(/Issued/)
  })

  it('real alerts keep their official / estimated classification', async () => {
    window.history.pushState({}, '', '/')
    mockedRisk.mockResolvedValue(makeRisk())
    renderWithProviders(<App />)
    const main = await screen.findByTestId('priority-alert')
    expect(main.querySelector('[data-testid="alert-kind"]')).toHaveTextContent('Official')
    expect(screen.getByTestId('alert-card').querySelector('[data-testid="alert-kind"]')).toHaveTextContent('Estimated')
    expect(screen.queryByText(/Simulated|Simulada/)).not.toBeInTheDocument()
    expect(screen.queryByTestId('demo-banner')).not.toBeInTheDocument()
  })
})

describe('the demo survives opening the detail, going back and reloading', () => {
  it('the links carry demo, level and also', async () => {
    renderWithProviders(<App />)
    const readAll = await screen.findByTestId('priority-read-all')
    expect(readAll).toHaveAttribute('href', `/alert/${DETAIL_ID}?demo=huayco&level=3&also=lluvia_intensa%3A2`)
    expect(screen.getByTestId('alert-card')).toHaveAttribute(
      'href',
      '/alert/demo-lluvia_intensa-2?demo=huayco&level=3&also=lluvia_intensa%3A2',
    )
  })

  it('detail: labeled Simulated, no "national weather service" text, back keeps the demo', async () => {
    renderWithProviders(<App />)
    await userEvent.click(await screen.findByTestId('priority-read-all'))

    expect(await screen.findByTestId('alert-kind')).toHaveTextContent('Simulated')
    const note = screen.getByTestId('alert-kind-note')
    expect(note).toHaveTextContent('No weather service issued it')
    expect(note).not.toHaveTextContent(/national weather service/i)
    expect(screen.getByTestId('detail-period')).toHaveTextContent('Simulated: it has no real period')

    const back = screen.getByRole('link', { name: '← Back' })
    expect(back).toHaveAttribute('href', '/?demo=huayco&level=3&also=lluvia_intensa%3A2')
    await userEvent.click(back)
    expect(await screen.findByTestId('priority-alert')).toBeInTheDocument()
    expect(screen.getByTestId('demo-banner')).toBeInTheDocument()
  })

  it('detail in Spanish and English', async () => {
    renderWithProviders(<App />)
    await userEvent.click(await screen.findByTestId('priority-read-all'))
    await screen.findByTestId('alert-kind')
    await toSpanish()
    expect(screen.getByTestId('alert-kind')).toHaveTextContent('Simulada')
    expect(screen.getByTestId('alert-kind-note')).toHaveTextContent('Ningún servicio meteorológico la emitió')
    expect(screen.getByTestId('alert-kind-note')).not.toHaveTextContent(/servicio meteorológico nacional/i)
    await toEnglish()
    expect(screen.getByTestId('alert-kind')).toHaveTextContent('Simulated')
  })

  it('a reload of the detail (same tab, saved response) is still labeled and still goes back with the demo', async () => {
    renderWithProviders(<App />)
    await screen.findByTestId('priority-alert') // the main screen saved its response
    const entry = { pathname: `/alert/${DETAIL_ID}`, search: QUERY }
    renderWithProviders(<App />, [entry])
    const kinds = await screen.findAllByTestId('alert-kind')
    expect(kinds.some((el) => el.textContent === 'Simulated')).toBe(true)
    expect(screen.getAllByRole('link', { name: '← Back' })[0]).toHaveAttribute(
      'href',
      '/?demo=huayco&level=3&also=lluvia_intensa%3A2',
    )
  })

  it('the label stays visible when the URL has no demo parameters but the loaded alert is a simulation', async () => {
    setUrl('')
    const risk = demoRisk()
    saveRisk(risk)
    renderWithProviders(<App />, [`/alert/${DETAIL_ID}`])
    expect(await screen.findByTestId('alert-kind')).toHaveTextContent('Simulated')
    expect(screen.getByTestId('alert-kind-note')).not.toHaveTextContent(/national weather service/i)
    expect(screen.getByRole('link', { name: '← Back' })).toHaveAttribute('href', '/')
    expect(screen.queryByTestId('demo-banner')).not.toBeInTheDocument()
  })

  it('opened in a new tab (nothing saved) it is rebuilt from the demo parameters', async () => {
    window.sessionStorage.clear()
    mockedRecs.mockResolvedValue(huaycoRecs())
    renderWithProviders(<App />, [{ pathname: `/alert/${DETAIL_ID}`, search: QUERY }])
    expect(await screen.findByTestId('alert-kind')).toHaveTextContent('Simulated')
    expect(await screen.findByTestId('recommendations')).toHaveTextContent(
      'Move away immediately from ravines',
    )
    expect(mockedRecs).toHaveBeenCalledWith('huayco', 'PE')
    await toSpanish()
    expect(screen.getByTestId('recommendations')).toHaveTextContent('Aléjate de inmediato de quebradas')
  })

  it('an unknown alert id without demo data still says it is unavailable', async () => {
    setUrl('')
    window.sessionStorage.clear()
    renderWithProviders(<App />, ['/alert/does-not-exist'])
    expect(await screen.findByRole('alert')).toHaveTextContent('no longer available')
  })
})
