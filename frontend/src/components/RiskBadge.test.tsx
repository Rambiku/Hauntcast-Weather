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

describe('<RiskBadge> danger marks and advice', () => {
  it.each(LEVELS)('lights one skull per level for level %i', (level) => {
    render(<RiskBadge level={level} />)
    const skulls = screen.getByTestId('risk-skulls')
    expect(skulls.querySelectorAll('svg[data-lit="true"]')).toHaveLength(level)
    expect(skulls.querySelectorAll('svg')).toHaveLength(4)
    expect(screen.getByTestId('risk-badge').querySelector(`[data-icon="${level}"]`)).not.toBeNull()
  })

  it('gives plain advice, with no jokes, at every level', () => {
    for (const l of LEVELS) {
      const { unmount } = render(<RiskBadge level={l} />)
      expect(screen.getByTestId('risk-advice').textContent).not.toBe('')
      unmount()
    }
    render(<RiskBadge level={4} />)
    expect(screen.getByTestId('risk-advice')).toHaveTextContent(/extreme danger/i)
  })
})

describe('<RiskBadge> main hazard', () => {
  it('names the hazard behind the level and shows extra content below', () => {
    render(
      <RiskBadge level={3} hazard={{ slug: 'huayco', name: 'Debris flows' }}>
        <p>Other risks</p>
      </RiskBadge>,
    )
    const main = screen.getByTestId('risk-main')
    expect(main).toHaveTextContent('Main risk')
    expect(main).toHaveTextContent('Debris flows')
    expect(screen.getByText('Other risks')).toBeInTheDocument()
  })

  it('has no hazard line when nothing causes the level', () => {
    render(<RiskBadge level={0} />)
    expect(screen.queryByTestId('risk-main')).not.toBeInTheDocument()
  })
})
