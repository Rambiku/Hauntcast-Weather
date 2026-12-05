import { vi } from 'vitest'

/**
 * Fake service worker + Push API + Notification API for jsdom (which has none of them).
 * `permission` is what the browser reports; `answer` is what the user picks in the prompt.
 */
export function stubPushApis(options: { permission?: NotificationPermission; answer?: NotificationPermission } = {}) {
  const subscription = {
    toJSON: () => ({ endpoint: 'https://fcm.googleapis.com/fcm/send/abc', keys: { p256dh: 'p256dh-key', auth: 'auth-secret' } }),
    unsubscribe: vi.fn().mockResolvedValue(true),
  }
  let current: typeof subscription | null = null
  const pushManager = {
    getSubscription: vi.fn(async () => current),
    subscribe: vi.fn(async () => {
      current = subscription
      return subscription
    }),
  }
  const registration = { pushManager }
  const serviceWorker = {
    register: vi.fn().mockResolvedValue(registration),
    ready: Promise.resolve(registration),
    getRegistration: vi.fn().mockResolvedValue(registration),
  }
  const notification = {
    permission: options.permission ?? 'default',
    requestPermission: vi.fn(async () => {
      notification.permission = options.answer ?? 'granted'
      return notification.permission
    }),
  }

  const define = (target: object, key: string, value: unknown) =>
    Object.defineProperty(target, key, { value, configurable: true, writable: true })
  define(window, 'PushManager', function PushManager() {})
  define(window, 'Notification', notification)
  define(navigator, 'serviceWorker', serviceWorker)

  return {
    subscription,
    pushManager,
    serviceWorker,
    notification,
    restore() {
      Reflect.deleteProperty(window, 'PushManager')
      Reflect.deleteProperty(window, 'Notification')
      Reflect.deleteProperty(navigator, 'serviceWorker')
    },
  }
}