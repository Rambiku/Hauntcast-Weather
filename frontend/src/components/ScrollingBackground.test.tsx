import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { BASE_SPEED_PX_PER_S, FAR_SPEED_FACTOR, computeTiming } from '../lib/backgroundTiming'
import { ScrollingBackground } from './ScrollingBackground'

describe('computeTiming', () => {
  it('moves the far layer slower than the foreground (0.4x of the base speed)', () => {
    const t = computeTiming(1280, 720)
    const pair = t.tileHeight * (1600 / 900) * 2
    expect(pair / t.nearDuration).toBeCloseTo(BASE_SPEED_PX_PER_S)
    expect(pair / t.farDuration).toBeCloseTo(BASE_SPEED_PX_PER_S * FAR_SPEED_FACTOR)
    expect(t.farDuration).toBeGreaterThan(t.nearDuration)
  })

  it('always covers the viewport, also on tall mobile screens', () => {
    const phone = computeTiming(375, 800)
    expect(phone.tileHeight).toBeGreaterThanOrEqual(800)
    const wide = computeTiming(2560, 600)
    expect(wide.tileHeight * (1600 / 900)).toBeGreaterThanOrEqual(2560)
  })
})

describe('<ScrollingBackground>', () => {
  it('is decorative: hidden from assistive technology and without alt text', () => {
    render(<ScrollingBackground paused={false} />)
    const root = screen.getByTestId('scrolling-background')
    expect(root).toHaveAttribute('aria-hidden', 'true')
    expect(root.querySelectorAll('img[alt=""]').length).toBeGreaterThan(0)
    expect(root.querySelectorAll('img:not([alt=""])')).toHaveLength(0)
  })

  it('reflects the paused state', () => {
    const { rerender } = render(<ScrollingBackground paused={false} />)
    expect(screen.getByTestId('scrolling-background')).toHaveAttribute('data-paused', 'false')
    rerender(<ScrollingBackground paused />)
    expect(screen.getByTestId('scrolling-background')).toHaveAttribute('data-paused', 'true')
  })
})