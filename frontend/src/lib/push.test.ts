import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, deletePush, fetchPushConfig, registerPush, syncPushPlaces } from '../api/client'
import { stubPushApis } from '../test/push'
import { PUSH_KEY, disablePush, enablePush, loadRegistration, pushSupport, syncPush, toPayload, urlBase64ToBytes } from './push'
import { LEVELS_KEY } from './placeLevels'
import type { SavedPlace } from './places'

vi.mock('../api/client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../api/client')>()),
  fetchPushConfig: vi.fn(),
  registerPush: vi.fn(),
  syncPushPlaces: vi.fn(),
  deletePush: vi.fn(),
}))

const place: SavedPlace = {
  id: 'PE:-16.41:-71.54',
  name: 'Arequipa',
  region: 'Arequipa',
  country_code: 'PE',
  lat: -16.409,
  lon: -71.537,
  saved_at: '2026-12-04T12:00:00.000Z',
}
const REG = { id: 'sub-1', token: 'secret-token' }

let apis: ReturnType<typeof stubPushApis>

beforeEach(() => {
  window.localStorage.clear()
  vi.mocked(fetchPushConfig).mockResolvedValue({ enabled: true, public_key: 'BEl62iUYgUivxIkv69yViEuiBIa-Ib9' })
  vi.mocked(registerPush).mockResolvedValue(REG)
  vi.mocked(syncPushPlaces).mockResolvedValue(undefined)
  vi.mocked(deletePush).mockResolvedValue(undefined)
  apis = stubPushApis()
})

afterEach(() => {
  apis.restore()
  vi.clearAllMocks()
})

describe('pushSupport', () => {
  it('needs service worker, Push API and Notification API', () => {
    expect(pushSupport()).toBe('supported')
    Reflect.deleteProperty(window, 'PushManager')
    expect(pushSupport()).toBe('unsupported')
  })
})

describe('urlBase64ToBytes', () => {
  it('decodes the URL-safe key the server sends', () => {
    expect(Array.from(urlBase64ToBytes('AQID'))).toEqual([1, 2, 3])
    expect(Array.from(urlBase64ToBytes('-_8'))).toEqual([251, 255])
  })
})

describe('toPayload', () => {
  it('sends the saved places with the last valid level the browser knows', () => {
    window.localStorage.setItem(LEVELS_KEY, JSON.stringify({ [place.id]: { level: 2, at: 'x' } }))
    expect(toPayload([place, { ...place, id: 'US:25.77:-80.19', name: 'Miami' }])).toEqual([
      { key: place.id, name: 'Arequipa', region: 'Arequipa', country_code: 'PE', lat: -16.409, lon: -71.537, level: 2 },
      { key: 'US:25.77:-80.19', name: 'Miami', region: 'Arequipa', country_code: 'PE', lat: -16.409, lon: -71.537, level: null },
    ])
  })
})

describe('enablePush', () => {
  it('asks the user, subscribes and registers the device with its places', async () => {
    expect(await enablePush([place], 'es')).toBe('on')
    expect(apis.notification.requestPermission).toHaveBeenCalledTimes(1)
    expect(apis.serviceWorker.register).toHaveBeenCalledWith('/sw.js')
    expect(apis.pushManager.subscribe).toHaveBeenCalledWith(
      expect.objectContaining({ userVisibleOnly: true, applicationServerKey: expect.any(Uint8Array) }),
    )
    const body = vi.mocked(registerPush).mock.calls[0][0]
    expect(body.lang).toBe('es')
    expect(body.subscription.endpoint).toContain('fcm.googleapis.com')
    expect(body.places.map((p) => p.key)).toEqual([place.id])
    expect(loadRegistration()).toEqual(REG)
  })

  it('does not ask for permission when the server cannot send pushes', async () => {
    vi.mocked(fetchPushConfig).mockResolvedValue({ enabled: false, public_key: null })
    expect(await enablePush([place], 'en')).toBe('server-off')
    expect(apis.notification.requestPermission).not.toHaveBeenCalled()
    expect(registerPush).not.toHaveBeenCalled()
  })

  it('stops when the user denies the permission', async () => {
    apis.restore()
    apis = stubPushApis({ answer: 'denied' })
    expect(await enablePush([place], 'en')).toBe('denied')
    expect(apis.pushManager.subscribe).not.toHaveBeenCalled()
    expect(registerPush).not.toHaveBeenCalled()
    expect(loadRegistration()).toBeNull()
  })

  it('treats a dismissed prompt as "not now"', async () => {
    apis.restore()
    apis = stubPushApis({ answer: 'default' })
    expect(await enablePush([place], 'en')).toBe('dismissed')
    expect(registerPush).not.toHaveBeenCalled()
  })

  it('reports an unsupported browser without asking anything', async () => {
    Reflect.deleteProperty(window, 'PushManager')
    expect(await enablePush([place], 'en')).toBe('unsupported')
    expect(fetchPushConfig).not.toHaveBeenCalled()
  })

  it('reuses an existing browser subscription instead of making a new one', async () => {
    await apis.pushManager.subscribe()
    apis.pushManager.subscribe.mockClear()
    await enablePush([place], 'en')
    expect(apis.pushManager.subscribe).not.toHaveBeenCalled()
  })
})

describe('disablePush', () => {
  it('removes the device from the server and the subscription from the browser', async () => {
    window.localStorage.setItem(PUSH_KEY, JSON.stringify(REG))
    await apis.pushManager.subscribe()
    await disablePush()
    expect(deletePush).toHaveBeenCalledWith(REG)
    expect(apis.subscription.unsubscribe).toHaveBeenCalledTimes(1)
    expect(loadRegistration()).toBeNull()
  })

  it.each([404, 401])('still turns off locally when the server answers %i (it no longer knows the device)', async (status) => {
    window.localStorage.setItem(PUSH_KEY, JSON.stringify(REG))
    vi.mocked(deletePush).mockRejectedValue(new ApiError(status, 'x'))
    await disablePush()
    expect(loadRegistration()).toBeNull()
  })

  it('keeps the registration when the server is unreachable, so the user can try again', async () => {
    window.localStorage.setItem(PUSH_KEY, JSON.stringify(REG))
    vi.mocked(deletePush).mockRejectedValue(new ApiError(503, 'down'))
    await expect(disablePush()).rejects.toBeInstanceOf(ApiError)
    expect(loadRegistration()).toEqual(REG)
  })
})

describe('syncPush', () => {
  it('does nothing without a registration', async () => {
    expect(await syncPush([place], 'en')).toBe('none')
    expect(syncPushPlaces).not.toHaveBeenCalled()
  })

  it('sends the current places and language', async () => {
    window.localStorage.setItem(PUSH_KEY, JSON.stringify(REG))
    expect(await syncPush([place], 'es')).toBe('synced')
    expect(syncPushPlaces).toHaveBeenCalledWith(REG, expect.objectContaining({ lang: 'es' }))
  })

  it.each([404, 401])('forgets a registration the server rejects (%i)', async (status) => {
    window.localStorage.setItem(PUSH_KEY, JSON.stringify(REG))
    vi.mocked(syncPushPlaces).mockRejectedValue(new ApiError(status, 'x'))
    expect(await syncPush([place], 'en')).toBe('lost')
    expect(loadRegistration()).toBeNull()
  })

  it('keeps the registration on a temporary failure', async () => {
    window.localStorage.setItem(PUSH_KEY, JSON.stringify(REG))
    vi.mocked(syncPushPlaces).mockRejectedValue(new ApiError(503, 'down'))
    await expect(syncPush([place], 'en')).rejects.toBeInstanceOf(ApiError)
    expect(loadRegistration()).toEqual(REG)
  })
})