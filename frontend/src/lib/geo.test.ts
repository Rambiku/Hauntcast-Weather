import { describe, expect, it } from 'vitest'
import { formatAccuracy } from './geo'

describe('formatAccuracy', () => {
  it.each([
    [3, '\u00b1 5 m'],
    [38, '\u00b1 40 m'],
    [99, '\u00b1 100 m'],
    [140, '\u00b1 150 m'],
    [1260, '\u00b1 1.3 km'],
  ])('%d m -> %s (never more precise than the device)', (meters, expected) => {
    expect(formatAccuracy(meters)).toBe(expected)
  })

  it('returns nothing for invalid values', () => {
    expect(formatAccuracy(Number.NaN)).toBe('')
    expect(formatAccuracy(-5)).toBe('')
  })
})