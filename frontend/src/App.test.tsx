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
    expect(await screen.findByText('Active alerts')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Español' })).toBeInTheDocument()
  })

  it('names the toggle with its visible text and marks its language (WCAG label-in-name)', async () => {
    renderWithProviders(<App />)
    await screen.findByText('Active alerts')
    const toggle = screen.getByRole('button', { name: 'Español' })
    expect(toggle).not.toHaveAttribute('aria-label')
    expect(toggle).toHaveAttribute('lang', 'es')

    await userEvent.click(toggle)
    expect(screen.getByRole('button', { name: 'English' })).toHaveAttribute('lang', 'en')
  })

  it('switches every piece of UI chrome to Spanish and back', async () => {
    renderWithProviders(<App />)
    await screen.findByText('Active alerts')

    await userEvent.click(screen.getByRole('button', { name: 'Español' }))

    expect(screen.getByText('Alertas de peligros naturales donde estás')).toBeInTheDocument()
    expect(screen.getByText('Alertas activas')).toBeInTheDocument()
    expect(screen.getByText('Qué hacer ahora')).toBeInTheDocument()
    expect(screen.getByText('Números de emergencia')).toBeInTheDocument()
    expect(screen.getAllByText(/Fuente:/).length).toBeGreaterThan(0)
    expect(screen.queryByText('Active alerts')).not.toBeInTheDocument()
    expect(document.documentElement.lang).toBe('es')

    await userEvent.click(screen.getByRole('button', { name: 'English' }))
    expect(screen.getByText('Active alerts')).toBeInTheDocument()
    expect(document.documentElement.lang).toBe('en')
  })

  it('persists the choice across reloads', async () => {
    const first = renderWithProviders(<App />)
    await screen.findByText('Active alerts')
    await userEvent.click(screen.getByRole('button', { name: 'Español' }))
    expect(window.localStorage.getItem('hauntcast.lang')).toBe('es')
    first.unmount()

    renderWithProviders(<App />)
    expect(await screen.findByText('Alertas activas')).toBeInTheDocument()
  })

  it('leaves official alert text in the source language', async () => {
    renderWithProviders(<App />)
    await screen.findByText('Active alerts')
    await userEvent.click(screen.getByRole('button', { name: 'Español' }))
    // The mock's official recommendation is Spanish already; an English alert
    // field must not be translated either.
    expect(screen.getByText(/Estar atentos a la información oficial/)).toBeInTheDocument()
  })
})
