import { describe, expect, it } from 'vitest'
import { apiBaseProblem, normalizeApiBase } from './baseUrl'

describe('normalizeApiBase', () => {
  it.each([
    [undefined, ''],
    ['', ''],
    ['  https://api.example.com  ', 'https://api.example.com'],
    ['https://api.example.com/', 'https://api.example.com'],
    ['https://api.example.com///', 'https://api.example.com'],
  ])('%j -> %j', (raw, expected) => {
    expect(normalizeApiBase(raw)).toBe(expected)
  })
})

describe('apiBaseProblem (deployed builds)', () => {
  it('accepts the https origin of the Render service, with or without a trailing slash', () => {
    expect(apiBaseProblem('https://hauntcast-api.onrender.com')).toBeNull()
    expect(apiBaseProblem('https://hauntcast-api.onrender.com/')).toBeNull()
  })

  it.each([
    [undefined, 'not set'],
    ['', 'not set'],
    ['hauntcast-api.onrender.com', 'not a valid URL'],
    ['http://hauntcast-api.onrender.com', 'https://'],
    ['https://user:pass@hauntcast-api.onrender.com', 'credentials'],
    ['https://hauntcast-api.onrender.com/api/v1', 'origin only'],
    ['https://hauntcast-api.onrender.com?x=1', 'origin only'],
  ])('rejects %j', (raw, message) => {
    expect(apiBaseProblem(raw)).toContain(message)
  })
})