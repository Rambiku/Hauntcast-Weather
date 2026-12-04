import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fetchRisk } from './api/client'
import App from './App'
import { makeRisk, mockGeolocation, renderWithProviders } from './test/utils'

vi.mock('./api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./api/client')>()),
  fetchRisk: vi.fn(),
}))

beforeEach(() => {
  vi.mocked(fetchRisk).mockResolvedValue(makeRisk())
  mockGeolocation('ok')
})

afterEach(() => {
  mockGeolocation('none')
})

describe('language toggle', () => {
  it('defaults to English', async () => {
    renderWithProviders(<App />)
    expect(await screen.findByText('Other possible risks')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Español' })).toBeInTheDocument()
  })

  it('names the toggle with its visible text and marks its language (WCAG label-in-name)', async () => {
    renderWithProviders(<App />)
    await screen.findByText('Other possible risks')
    const toggle = screen.getByRole('button', { name: 'Español' })
    expect(toggle).not.toHaveAttribute('aria-label')
    expect(toggle).toHaveAttribute('lang', 'es')

    await userEvent.click(toggle)
    expect(screen.getByRole('button', { name: 'English' })).toHaveAttribute('lang', 'en')
  })

  it('switches every piece of UI chrome to Spanish and back', async () => {
    renderWithProviders(<App />)
    await screen.findByText('Other possible risks')

    await userEvent.click(screen.getByRole('button', { name: 'Español' }))

    expect(screen.getByText('Alertas de peligros naturales donde estás')).toBeInTheDocument()
    expect(screen.getByText('Otros riesgos posibles')).toBeInTheDocument()
    expect(screen.getByText('Qué hacer ahora')).toBeInTheDocument()
    expect(screen.getByText('Números de emergencia')).toBeInTheDocument()
    expect(screen.getAllByText(/Fuente:/).length).toBeGreaterThan(0)
    expect(screen.queryByText('Other possible risks')).not.toBeInTheDocument()
    expect(document.documentElement.lang).toBe('es')

    await userEvent.click(screen.getByRole('button', { name: 'English' }))
    expect(screen.getByText('Other possible risks')).toBeInTheDocument()
    expect(document.documentElement.lang).toBe('en')
  })

  it('persists the choice across reloads', async () => {
    const first = renderWithProviders(<App />)
    await screen.findByText('Other possible risks')
    await userEvent.click(screen.getByRole('button', { name: 'Español' }))
    expect(window.localStorage.getItem('hauntcast.lang')).toBe('es')
    first.unmount()

    renderWithProviders(<App />)
    expect(await screen.findByText('Otros riesgos posibles')).toBeInTheDocument()
  })

  it('leaves official alert text in the source language', async () => {
    renderWithProviders(<App />)
    await screen.findByText('Other possible risks')
    await userEvent.click(screen.getByRole('button', { name: 'Español' }))
    // The mock's official recommendation is Spanish already; an English alert
    // field must not be translated either.
    expect(screen.getAllByText(/Estar atentos a la información oficial/).length).toBeGreaterThan(0)
  })
})

describe('background motion', () => {
  it('can be paused and resumed with a labeled button', async () => {
    renderWithProviders(<App />)
    const bg = await screen.findByTestId('scrolling-background')
    expect(bg).toHaveAttribute('data-paused', 'false')

    await userEvent.click(screen.getByRole('button', { name: 'Reduce motion' }))
    expect(bg).toHaveAttribute('data-paused', 'true')
    expect(window.localStorage.getItem('hauntcast.background.paused')).toBe('1')

    await userEvent.click(screen.getByRole('button', { name: 'Restore motion' }))
    expect(bg).toHaveAttribute('data-paused', 'false')
  })

  it('keeps the content readable and available while the background is paused', async () => {
    window.localStorage.setItem('hauntcast.background.paused', '1')
    renderWithProviders(<App />)
    expect(await screen.findByTestId('priority-alert')).toBeInTheDocument()
  })
})