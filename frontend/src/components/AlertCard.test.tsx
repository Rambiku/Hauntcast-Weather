import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes, useLocation } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import { makeAlert, renderWithProviders } from '../test/utils'
import { AlertCard } from './AlertCard'

function DetailProbe() {
  const { pathname, state } = useLocation()
  return (
    <div>
      <p data-testid="path">{pathname}</p>
      <p data-testid="state-id">{(state as { alert: { id: string } }).alert.id}</p>
    </div>
  )
}

describe('<AlertCard>', () => {
  it('shows hazard, level, kind and source', () => {
    renderWithProviders(<AlertCard alert={makeAlert()} country="PE" />)
    const card = screen.getByTestId('alert-card')
    expect(card).toHaveTextContent('Debris flows')
    expect(card).toHaveTextContent('3 · Danger / Peligro')
    expect(card).toHaveTextContent('Official')
    expect(card).toHaveTextContent('senamhi')
  })

  it('labels estimated alerts as estimated', () => {
    renderWithProviders(
      <AlertCard alert={makeAlert({ kind: 'estimated', level: 2 })} country="PE" />,
    )
    expect(screen.getByTestId('alert-card')).toHaveTextContent('Estimated')
  })

  it('navigates to /alert/:id passing the alert in router state', async () => {
    const alert = makeAlert({ id: 'urn:oid:2.49.0.1.840.0.abc123' })
    renderWithProviders(
      <Routes>
        <Route path="/" element={<AlertCard alert={alert} country="US" />} />
        <Route path="/alert/:id" element={<DetailProbe />} />
      </Routes>,
    )

    await userEvent.click(screen.getByTestId('alert-card'))

    expect(screen.getByTestId('path')).toHaveTextContent(
      '/alert/urn%3Aoid%3A2.49.0.1.840.0.abc123',
    )
    expect(screen.getByTestId('state-id')).toHaveTextContent(alert.id)
  })

  it('is reachable by keyboard', async () => {
    renderWithProviders(<AlertCard alert={makeAlert()} country="PE" />)
    await userEvent.tab()
    expect(screen.getByTestId('alert-card')).toHaveFocus()
  })
})
