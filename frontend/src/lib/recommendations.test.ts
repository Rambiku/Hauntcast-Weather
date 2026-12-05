import { describe, expect, it } from 'vitest'
import type { Recommendation } from '../types/api'
import { localizedActions } from './recommendations'

const base: Recommendation = {
  before: ['Before A.', 'Before B.'],
  during: ['During A.', 'During B.', 'During C.'],
  after: ['After A.'],
  source: 'INDECI',
  translations: {
    es: {
      before: ['Antes A.', 'Antes B.'],
      during: ['Durante A.', '', 'Durante C.'],
      after: ['Después A.'],
    },
  },
}

describe('localizedActions', () => {
  it('returns the English lists for English, untouched', () => {
    expect(localizedActions(base, 'before', 'en')).toBe(base.before)
  })

  it('returns the Spanish text of each action, in the same order', () => {
    expect(localizedActions(base, 'before', 'es')).toEqual(['Antes A.', 'Antes B.'])
    expect(localizedActions(base, 'after', 'es')).toEqual(['Después A.'])
  })

  it('falls back to English for the one action that has no translation', () => {
    expect(localizedActions(base, 'during', 'es')).toEqual(['Durante A.', 'During B.', 'Durante C.'])
  })

  it.each([null, undefined, '   ', 7, {}])('treats %j as a missing translation', (hole) => {
    const rec = { ...base, translations: { es: { before: [hole, 'Antes B.'] } } } as unknown as Recommendation
    expect(localizedActions(rec, 'before', 'es')).toEqual(['Before A.', 'Antes B.'])
  })

  it('keeps English for actions beyond a shorter Spanish list and ignores extras', () => {
    const shorter = { ...base, translations: { es: { before: ['Antes A.'] } } }
    expect(localizedActions(shorter, 'before', 'es')).toEqual(['Antes A.', 'Before B.'])
    const longer = { ...base, translations: { es: { after: ['Después A.', 'Sobrante.'] } } }
    expect(localizedActions(longer, 'after', 'es')).toEqual(['Después A.'])
  })

  it('works with a response saved before translations existed', () => {
    const legacy: Recommendation = { before: ['Only English.'], during: [], after: [], source: 'INDECI' }
    expect(localizedActions(legacy, 'before', 'es')).toEqual(['Only English.'])
    expect(localizedActions({ ...legacy, translations: {} }, 'before', 'es')).toEqual(['Only English.'])
    expect(localizedActions({ ...legacy, translations: { es: undefined } }, 'before', 'es')).toEqual([
      'Only English.',
    ])
  })

  it('is empty when there are no recommendations at all', () => {
    expect(localizedActions(undefined, 'during', 'es')).toEqual([])
    expect(localizedActions(undefined, 'during', 'en')).toEqual([])
  })

  it('does not mutate the response (so a language switch can go back)', () => {
    const copy = structuredClone(base)
    localizedActions(base, 'during', 'es')
    expect(base).toEqual(copy)
  })
})