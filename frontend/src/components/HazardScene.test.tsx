import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import hazards from '../mocks/hazards.json'
import { HazardScene } from './HazardScene'

describe('<HazardScene>', () => {
  it.each([
    ['sismo', '🫨'],
    ['lluvia_intensa', '🌧️'],
    ['huayco', '🏔️'],
  ])('renders the emoji for %s', (slug, emoji) => {
    render(<HazardScene hazard={slug} level={2} />)
    expect(screen.getByTestId('hazard-emoji')).toHaveTextContent(emoji)
  })

  it('falls back to a warning icon for an unknown slug without throwing', () => {
    render(<HazardScene hazard="not_a_hazard" level={1} />)
    expect(screen.getByTestId('hazard-emoji')).toHaveTextContent('⚠️')
    expect(screen.getByText('not_a_hazard')).toBeInTheDocument()
  })

  it('has a real emoji for every one of the 23 catalog slugs', () => {
    for (const { slug } of hazards.hazards) {
      const { unmount } = render(<HazardScene hazard={slug} level={1} />)
      expect(screen.getByTestId('hazard-emoji')).not.toHaveTextContent('⚠️')
      unmount()
    }
  })

  it('names the hazard for screen readers', () => {
    render(<HazardScene hazard="sismo" level={3} />)
    expect(screen.getByText('Earthquake')).toBeInTheDocument()
  })
})
