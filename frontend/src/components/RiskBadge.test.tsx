import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { LEVEL_META } from '../lib/levels'
import type { Level } from '../types/api'
import { RiskBadge } from './RiskBadge'

const LEVELS: Level[] = [0, 1, 2, 3, 4]

describe('<RiskBadge>', () => {
  it.each(LEVELS)('shows number, English and Spanish name for level %i', (level) => {
    render(<RiskBadge level={level} />)
    const badge = screen.getByTestId('risk-badge')
    expect(badge).toHaveTextContent(String(level))
    expect(badge).toHaveTextContent(LEVEL_META[level].en)
    expect(badge).toHaveTextContent(LEVEL_META[level].es)
  })

  it.each(LEVELS)('exposes an accessible name for level %i', (level) => {
    render(<RiskBadge level={level} />)
    expect(screen.getByRole('img')).toHaveAccessibleName(
      `Risk level ${level}: ${LEVEL_META[level].en}`,
    )
  })

  it('uses the level color from the shared lookup', () => {
    render(<RiskBadge level={3} />)
    const style = screen.getByTestId('risk-badge').getAttribute('style') ?? ''
    expect(style).toContain(LEVEL_META[3].color)
  })

  it('uses a different color for every level', () => {
    const colors = new Set(LEVELS.map((l) => LEVEL_META[l].color))
    expect(colors.size).toBe(5)
  })
})
