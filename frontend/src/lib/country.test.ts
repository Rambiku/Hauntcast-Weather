import { afterEach, describe, expect, it, vi } from 'vitest'
import { countryName } from './country'

describe('countryName', () => {
  it.each([
    ['PE', 'en', 'Peru'],
    ['PE', 'es', 'Perú'],
    ['US', 'en', 'United States'],
    ['US', 'es', 'Estados Unidos'],
    ['MX', 'en', 'Mexico'],
    ['MX', 'es', 'México'],
  ] as const)('%s in %s is "%s"', (code, lang, expected) => {
    expect(countryName(code, lang)).toBe(expected)
  })

  it('accepts lowercase codes and surrounding whitespace', () => {
    expect(countryName(' pe ', 'en')).toBe('Peru')
  })

  it.each(['', 'P', 'PER', 'P1', '12', 'U S'])('falls back to the input for invalid code %j', (code) => {
    expect(countryName(code, 'en')).toBe(code)
  })
})

describe('countryName fallbacks when the browser cannot resolve a name', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.resetModules()
  })

  async function loadWithIntl(intl: unknown) {
    vi.resetModules()
    vi.stubGlobal('Intl', intl)
    return (await import('./country')).countryName
  }

  it('returns the ISO code when Intl.DisplayNames does not exist', async () => {
    const countryNameNoIntl = await loadWithIntl({ DisplayNames: undefined })
    expect(countryNameNoIntl('PE', 'en')).toBe('PE')
  })

  it('returns the ISO code when the engine echoes the code back', async () => {
    class Echo {
      of(code: string) {
        return code
      }
    }
    const fn = await loadWithIntl({ DisplayNames: Echo })
    expect(fn('PE', 'es')).toBe('PE')
  })

  it('returns the ISO code when DisplayNames throws', async () => {
    class Broken {
      of(): string {
        throw new RangeError('boom')
      }
    }
    const fn = await loadWithIntl({ DisplayNames: Broken })
    expect(fn('PE', 'en')).toBe('PE')
  })

  it('returns the ISO code when the constructor throws', async () => {
    class Unsupported {
      constructor() {
        throw new RangeError('unsupported locale')
      }
    }
    const fn = await loadWithIntl({ DisplayNames: Unsupported })
    expect(fn('PE', 'en')).toBe('PE')
  })
})
