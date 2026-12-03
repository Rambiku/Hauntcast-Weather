import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useBackgroundMotion } from './useBackgroundMotion'

function mockReducedMotion(matches: boolean) {
  vi.stubGlobal(
    'matchMedia',
    vi.fn().mockReturnValue({
      matches,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }),
  )
  window.matchMedia = globalThis.matchMedia
}

beforeEach(() => {
  window.localStorage.clear()
})

afterEach(() => {
  vi.unstubAllGlobals()
  Reflect.deleteProperty(window, 'matchMedia')
})

describe('useBackgroundMotion', () => {
  it('moves by default', () => {
    const { result } = renderHook(() => useBackgroundMotion())
    expect(result.current.paused).toBe(false)
  })

  it('toggles and remembers the choice', () => {
    const { result, unmount } = renderHook(() => useBackgroundMotion())
    act(() => result.current.toggle())
    expect(result.current.paused).toBe(true)
    unmount()

    const again = renderHook(() => useBackgroundMotion())
    expect(again.result.current.paused).toBe(true)
    act(() => again.result.current.toggle())
    expect(again.result.current.paused).toBe(false)
  })

  it('never moves when the OS asks for reduced motion', () => {
    mockReducedMotion(true)
    const { result } = renderHook(() => useBackgroundMotion())
    expect(result.current.reducedMotion).toBe(true)
    expect(result.current.paused).toBe(true)
  })
})