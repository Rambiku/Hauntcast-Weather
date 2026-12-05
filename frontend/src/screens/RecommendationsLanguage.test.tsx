import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchRecommendations, fetchRisk } from '../api/client'
import App from '../App'
import { makeRisk, mockGeolocation, renderWithProviders } from '../test/utils'
import type { RiskResponse } from '../types/api'

vi.mock('../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/client')>()),
  fetchRisk: vi.fn(),
  fetchRecommendations: vi.fn(),
}))

const mockedRisk = vi.mocked(fetchRisk)
const mockedRecs = vi.mocked(fetchRecommendations)

const EN_DURING_1 = 'Move away immediately from ravines, channels and slopes when heavy rain begins.'
const ES_DURING_1 = 'Aléjate de inmediato de quebradas, canales y laderas cuando empiece la lluvia fuerte.'
const EN_DURING_2 = 'Do not attempt to cross an active debris flow on foot or by vehicle.'
const ES_DURING_2 = 'No intentes cruzar un huayco activo a pie ni en vehículo.'
const EN_BEFORE_1 = 'Identify whether your home is near a ravine, dry riverbed or steep slope.'
const ES_BEFORE_1 = 'Identifica si tu casa está cerca de una quebrada, un cauce seco o una ladera empinada.'
const OFFICIAL = 'Estar atentos a la información oficial de SENAMHI y autoridades locales.'

beforeEach(() => {
  mockedRisk.mockReset()
  mockedRecs.mockReset()
  mockGeolocation('ok')
})

afterEach(() => {
  mockGeolocation('none')
})

const toSpanish = () => userEvent.click(screen.getByRole('button', { name: 'Español' }))
const toEnglish = () => userEvent.click(screen.getByRole('button', { name: 'English' }))

function renderApp(risk: RiskResponse = makeRisk()) {
  mockedRisk.mockResolvedValue(risk)
  return renderWithProviders(<App />)
}

describe('"What to do now" and the carousel follow the active language', () => {
  it('switches EN -> ES -> EN at once, without asking the server again', async () => {
    renderApp()
    const whatToDo = await screen.findByTestId('what-to-do')
    expect(whatToDo).toHaveTextContent(EN_DURING_1)
    expect(screen.getByTestId('priority-step')).toHaveTextContent(EN_DURING_1)
    expect(mockedRisk).toHaveBeenCalledTimes(1)

    await toSpanish()
    expect(whatToDo).toHaveTextContent(ES_DURING_1)
    expect(whatToDo).toHaveTextContent(ES_DURING_2)
    expect(whatToDo).not.toHaveTextContent(EN_DURING_1)
    expect(screen.getByTestId('priority-step')).toHaveTextContent(ES_DURING_1)

    await toEnglish()
    expect(whatToDo).toHaveTextContent(EN_DURING_1)
    expect(screen.getByTestId('priority-step')).toHaveTextContent(EN_DURING_1)
    // The response was already in memory: the switch never fetched it again.
    expect(mockedRisk).toHaveBeenCalledTimes(1)
  })

  it('keeps the carousel position and the chosen phase when the language changes', async () => {
    renderApp()
    await screen.findByTestId('priority-step')
    await userEvent.click(screen.getByRole('button', { name: 'Next' }))
    expect(screen.getByTestId('priority-step')).toHaveTextContent(EN_DURING_2)

    await toSpanish()
    expect(screen.getByTestId('priority-step')).toHaveTextContent(ES_DURING_2)
    expect(screen.getByTestId('priority-recs')).toHaveTextContent('2 de 2')

    await userEvent.click(screen.getByRole('button', { name: 'Antes' }))
    expect(screen.getByTestId('priority-step')).toHaveTextContent(ES_BEFORE_1)
    await toEnglish()
    expect(screen.getByTestId('priority-step')).toHaveTextContent(EN_BEFORE_1)
  })

  it('uses a response restored from the cache (sessionStorage) with the same switch', async () => {
    const first = renderApp()
    await screen.findByTestId('what-to-do')
    first.unmount()

    // A second visit: the server answers from its own cache, the browser keeps its copy.
    mockedRisk.mockResolvedValue(makeRisk())
    renderWithProviders(<App />)
    expect(await screen.findByTestId('what-to-do')).toHaveTextContent(EN_DURING_1)
    await toSpanish()
    expect(screen.getByTestId('what-to-do')).toHaveTextContent(ES_DURING_1)
    expect(JSON.parse(window.sessionStorage.getItem('hauntcast.lastRisk') ?? '{}').recommendations.huayco.during[0]).toBe(
      EN_DURING_1,
    ) // the stored data stays English: only the rendering changes
  })

  it('shows English for the one action that has no Spanish text and Spanish for the rest', async () => {
    const risk = makeRisk()
    risk.recommendations.huayco.translations = { es: { during: ['', ES_DURING_2] } }
    renderApp(risk)
    await screen.findByTestId('what-to-do')
    await toSpanish()
    const whatToDo = screen.getByTestId('what-to-do')
    expect(whatToDo).toHaveTextContent(EN_DURING_1)
    expect(whatToDo).toHaveTextContent(ES_DURING_2)
  })

  it('falls back to English when the response has no translations at all', async () => {
    const risk = makeRisk()
    delete risk.recommendations.huayco.translations
    renderApp(risk)
    await screen.findByTestId('what-to-do')
    await toSpanish()
    expect(screen.getByTestId('what-to-do')).toHaveTextContent(EN_DURING_1)
    expect(screen.getByTestId('priority-step')).toHaveTextContent(EN_DURING_1)
  })

  it('never translates the official recommendation of the provider', async () => {
    renderApp()
    const whatToDo = await screen.findByTestId('what-to-do')
    expect(whatToDo).toHaveTextContent(OFFICIAL)
    await toSpanish()
    expect(whatToDo).toHaveTextContent(OFFICIAL)
    await toEnglish()
    expect(whatToDo).toHaveTextContent(OFFICIAL)
    expect(screen.getByTestId('priority-official-advice')).toHaveTextContent(OFFICIAL)
  })
})

describe('the alert detail follows the active language', () => {
  async function openDetail() {
    renderApp()
    await userEvent.click(await screen.findByTestId('priority-read-all'))
    return screen.findByTestId('recommendations')
  }

  it('lists before / during / after in the active language and switches back', async () => {
    const recs = await openDetail()
    expect(recs).toHaveTextContent(EN_BEFORE_1)
    expect(recs).toHaveTextContent(EN_DURING_1)

    await toSpanish()
    expect(recs).toHaveTextContent(ES_BEFORE_1)
    expect(recs).toHaveTextContent(ES_DURING_2)
    expect(recs).not.toHaveTextContent(EN_BEFORE_1)

    await toEnglish()
    expect(recs).toHaveTextContent(EN_BEFORE_1)
    expect(recs).not.toHaveTextContent(ES_BEFORE_1)
    expect(mockedRecs).not.toHaveBeenCalled() // the data came with the risk response
  })

  it('keeps the official advice in the provider language', async () => {
    await openDetail()
    await toSpanish()
    expect(within(screen.getByTestId('official-advice')).getByText(OFFICIAL)).toBeInTheDocument()
  })

  it('uses translations fetched from /recommendations when the risk response had none', async () => {
    const risk = makeRisk()
    delete (risk.recommendations as Record<string, unknown>).huayco
    mockedRecs.mockResolvedValue({
      hazard: 'huayco',
      country: 'PE',
      before: ['Know your evacuation route.'],
      during: ['Move away from ravines.'],
      after: ['Wait for the all-clear.'],
      source: 'INDECI',
      translations: {
        es: { before: ['Conoce tu ruta de evacuación.'], during: ['Aléjate de las quebradas.'], after: [''] },
      },
    })
    renderApp(risk)
    await userEvent.click(await screen.findByTestId('priority-read-all'))
    const recs = await screen.findByTestId('recommendations')
    await toSpanish()
    expect(recs).toHaveTextContent('Conoce tu ruta de evacuación.')
    expect(recs).toHaveTextContent('Aléjate de las quebradas.')
    expect(recs).toHaveTextContent('Wait for the all-clear.') // blank translation -> English for that action
    expect(mockedRecs).toHaveBeenCalledTimes(1)
  })
})
