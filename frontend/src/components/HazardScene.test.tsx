import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import en from '../i18n/en.json'
import es from '../i18n/es.json'
import { SCENE_SLUGS } from '../lib/sceneSlugs'
import hazards from '../mocks/hazards.json'
import { HazardScene } from './HazardScene'

describe('<HazardScene>', () => {
  it.each(['sismo', 'lluvia_intensa', 'huayco', 'helada', 'ola_calor', 'radiacion_uv'])(
    'renders the animated illustration for %s',
    (slug) => {
      render(<HazardScene hazard={slug} level={2} />)
      const art = screen.getByTestId('hazard-animation')
      expect(art).toHaveAttribute('data-hazard', slug)
      expect(screen.queryByTestId('hazard-emoji')).not.toBeInTheDocument()
    },
  )

  it('describes the scene in words for screen readers', () => {
    render(<HazardScene hazard="huayco" level={3} />)
    expect(screen.getByRole('img')).toHaveAccessibleName(en['scene.huayco'])
  })

  it('falls back to a static emoji when a hazard has no scene', () => {
    render(<HazardScene hazard="oleaje" level={2} />)
    expect(screen.getByTestId('hazard-emoji')).toHaveTextContent('🌊')
  })

  it('falls back to a warning icon for an unknown slug without throwing', () => {
    render(<HazardScene hazard="not_a_hazard" level={1} />)
    expect(screen.getByTestId('hazard-emoji')).toHaveTextContent('⚠️')
    expect(screen.getByText('not_a_hazard')).toBeInTheDocument()
  })

  it('shows a scene or a real emoji for every one of the 23 catalog slugs', () => {
    for (const { slug } of hazards.hazards) {
      const { unmount, container } = render(<HazardScene hazard={slug} level={1} />)
      const art = container.querySelector('[data-testid="hazard-animation"]')
      const emoji = container.querySelector('[data-testid="hazard-emoji"]')
      expect(art !== null || (emoji !== null && emoji.textContent !== '⚠️')).toBe(true)
      unmount()
    }
  })

  it('has a description in both languages and a drawing for every scene', () => {
    const catalog = new Set(hazards.hazards.map((h) => h.slug))
    for (const slug of SCENE_SLUGS) {
      expect(catalog.has(slug)).toBe(true)
      expect(en).toHaveProperty(`scene.${slug}`)
      expect(es).toHaveProperty(`scene.${slug}`)
      const { unmount } = render(<HazardScene hazard={slug} level={2} />)
      expect(screen.getByTestId('hazard-animation')).toBeInTheDocument()
      unmount()
    }
  })

  it('names the hazard in the caption', () => {
    render(<HazardScene hazard="sismo" level={3} />)
    expect(screen.getByText('Earthquake')).toBeInTheDocument()
  })
})
