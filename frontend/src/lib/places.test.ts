import { beforeEach, describe, expect, it } from 'vitest'
import {
  PLACES_KEY,
  PLACES_LIMIT,
  addPlace,
  loadPlaces,
  persistPlaces,
  placeFromLocation,
  placeId,
  removePlace,
  roundCoordinate,
  type SavedPlace,
} from './places'

beforeEach(() => window.localStorage.clear())

const place = (n: number): SavedPlace => ({
  id: `PE:-1${n}.00:-71.00`,
  name: `Place ${n}`,
  region: null,
  country_code: 'PE',
  lat: -10 - n,
  lon: -71,
  saved_at: '2026-12-04T12:00:00.000Z',
})

describe('place ids', () => {
  it('are stable and built from the rounded coordinates', () => {
    expect(placeId('pe', -16.4091, -71.5372)).toBe('PE:-16.41:-71.54')
    expect(placeId('PE', -16.409, -71.537)).toBe('PE:-16.41:-71.54')
    // two readings of the same place a few meters apart are the same id
    expect(placeId('PE', -16.4094, -71.5374)).toBe(placeId('PE', -16.4091, -71.5372))
  })

  it('never contains a negative zero', () => {
    expect(placeId('GH', -0.0004, 0.0001)).toBe('GH:0.00:0.00')
  })

  it('stores about 100 m of precision, not an exact position', () => {
    expect(roundCoordinate(-16.409123456)).toBe(-16.409)
  })

  it('comes from the resolved location with a readable name', () => {
    const p = placeFromLocation(
      { lat: -16.409123, lon: -71.537456, country_code: 'pe', region: 'Arequipa', city: 'Arequipa' },
      new Date('2026-12-04T12:00:00Z'),
    )
    expect(p).toMatchObject({ id: 'PE:-16.41:-71.54', name: 'Arequipa', country_code: 'PE', lat: -16.409, lon: -71.537 })
    const noName = placeFromLocation({ lat: 1, lon: 2, country_code: 'EC', region: null, city: null })
    expect(noName.name).toBe('1.00, 2.00')
  })
})

describe('add / remove', () => {
  it('does not add the same place twice', () => {
    const first = addPlace([], place(1))
    expect(first.added).toBe(true)
    const again = addPlace(first.places, { ...place(1), name: 'Same place, other name' })
    expect(again).toMatchObject({ added: false, reason: 'duplicate' })
    expect(again.places).toHaveLength(1)
  })

  it(`stops at ${PLACES_LIMIT} places`, () => {
    let places: SavedPlace[] = []
    for (let i = 0; i < PLACES_LIMIT; i += 1) places = addPlace(places, place(i)).places
    const over = addPlace(places, place(99))
    expect(over).toMatchObject({ added: false, reason: 'limit' })
    expect(over.places).toHaveLength(PLACES_LIMIT)
  })

  it('removes by id and leaves the rest', () => {
    const places = [place(1), place(2), place(3)]
    expect(removePlace(places, place(2).id).map((p) => p.name)).toEqual(['Place 1', 'Place 3'])
    expect(removePlace(places, 'XX:0.00:0.00')).toEqual(places)
  })
})

describe('storage', () => {
  it('survives a reload (write then read)', () => {
    persistPlaces([place(1), place(2)])
    expect(loadPlaces().map((p) => p.id)).toEqual([place(1).id, place(2).id])
  })

  it('drops damaged and duplicated entries instead of crashing', () => {
    window.localStorage.setItem(
      PLACES_KEY,
      JSON.stringify([place(1), place(1), { id: 'bad' }, null, 'x', { ...place(2), lat: 999 }, { ...place(3), name: '' }, place(4)]),
    )
    expect(loadPlaces().map((p) => p.name)).toEqual(['Place 1', 'Place 4'])
  })

  it.each(['not json', '{"a":1}', 'null', '42'])('reads %s as an empty list', (raw) => {
    window.localStorage.setItem(PLACES_KEY, raw)
    expect(loadPlaces()).toEqual([])
  })

  it('reads an empty list when nothing was saved', () => {
    expect(loadPlaces()).toEqual([])
  })
})