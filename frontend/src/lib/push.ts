import {
  ApiError,
  deletePush,
  fetchPushConfig,
  registerPush,
  syncPushPlaces,
  type PushPlacePayload,
  type PushRegistration,
} from '../api/client'
import { getReference } from './placeLevels'
import type { SavedPlace } from './places'

/** Where the manage token of this device's subscription is kept (never sent anywhere else). */
export const PUSH_KEY = 'hauntcast.push'

export type PushSupport = 'supported' | 'unsupported'

/** Service worker + Push API + Notification API are all needed (not available in many in-app browsers). */
export function pushSupport(): PushSupport {
  const ok =
    typeof navigator !== 'undefined' &&
    'serviceWorker' in navigator &&
    typeof window !== 'undefined' &&
    'PushManager' in window &&
    'Notification' in window
  return ok ? 'supported' : 'unsupported'
}

export function loadRegistration(): PushRegistration | null {
  try {
    const raw = window.localStorage.getItem(PUSH_KEY)
    if (!raw) return null
    const data = JSON.parse(raw) as Partial<PushRegistration>
    return typeof data.id === 'string' && typeof data.token === 'string' ? { id: data.id, token: data.token } : null
  } catch {
    return null
  }
}

function saveRegistration(registration: PushRegistration | null): void {
  try {
    if (registration) window.localStorage.setItem(PUSH_KEY, JSON.stringify(registration))
    else window.localStorage.removeItem(PUSH_KEY)
  } catch {
    // Storage blocked: alerts work until the page is closed.
  }
}

export function toPayload(places: SavedPlace[]): PushPlacePayload[] {
  return places.map((p) => ({
    key: p.id,
    name: p.name,
    region: p.region,
    country_code: p.country_code,
    lat: p.lat,
    lon: p.lon,
    level: getReference(p.id),
  }))
}

/** The VAPID public key arrives as URL-safe base64; the Push API wants bytes. */
export function urlBase64ToBytes(value: string): Uint8Array<ArrayBuffer> {
  const padded = value + '='.repeat((4 - (value.length % 4)) % 4)
  const raw = window.atob(padded.replace(/-/g, '+').replace(/_/g, '/'))
  const bytes = new Uint8Array(new ArrayBuffer(raw.length))
  for (let i = 0; i < raw.length; i += 1) bytes[i] = raw.charCodeAt(i)
  return bytes
}

export type EnableResult = 'on' | 'denied' | 'dismissed' | 'server-off' | 'unsupported'

async function registerWorker(): Promise<ServiceWorkerRegistration> {
  await navigator.serviceWorker.register('/sw.js')
  return navigator.serviceWorker.ready
}

/**
 * Turn alerts on for this device. Must be called from a click: the permission prompt is only
 * shown here, never on load.
 */
export async function enablePush(places: SavedPlace[], lang: 'en' | 'es'): Promise<EnableResult> {
  if (pushSupport() === 'unsupported') return 'unsupported'

  const config = await fetchPushConfig()
  if (!config.enabled || !config.public_key) return 'server-off'

  const permission = await Notification.requestPermission()
  if (permission === 'denied') return 'denied'
  if (permission !== 'granted') return 'dismissed'

  const worker = await registerWorker()
  const subscription =
    (await worker.pushManager.getSubscription()) ??
    (await worker.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToBytes(config.public_key),
    }))

  const registration = await registerPush({ subscription: subscription.toJSON(), lang, places: toPayload(places) })
  saveRegistration(registration)
  return 'on'
}

/** Turn alerts off: the server forgets the device and the browser drops the subscription. */
export async function disablePush(): Promise<void> {
  const registration = loadRegistration()
  try {
    if (registration) await deletePush(registration)
  } catch (error) {
    // 404 / 401: the server no longer knows it, which is what we wanted. Anything else: keep
    // the registration so the user can try again instead of silently staying subscribed.
    if (!(error instanceof ApiError && (error.status === 404 || error.status === 401))) throw error
  }
  saveRegistration(null)
  if (pushSupport() === 'supported') {
    const worker = await navigator.serviceWorker.getRegistration('/sw.js')
    const subscription = await worker?.pushManager.getSubscription()
    await subscription?.unsubscribe()
  }
}

/** Keep the server's list of watched places equal to the saved places. */
export async function syncPush(places: SavedPlace[], lang: 'en' | 'es'): Promise<'synced' | 'lost' | 'none'> {
  const registration = loadRegistration()
  if (!registration) return 'none'
  try {
    await syncPushPlaces(registration, { lang, places: toPayload(places) })
    return 'synced'
  } catch (error) {
    if (error instanceof ApiError && (error.status === 404 || error.status === 401)) {
      saveRegistration(null) // the server removed this device (expired or turned off)
      return 'lost'
    }
    throw error
  }
}