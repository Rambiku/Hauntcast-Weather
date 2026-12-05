/* Service worker: shows Web Push notifications while the app is closed.
 * It only handles `push` and `notificationclick`; it caches nothing and never touches fetches. */
self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()))

self.addEventListener('push', (event) => {
  let data = {}
  try {
    data = event.data ? event.data.json() : {}
  } catch {
    data = { body: event.data ? event.data.text() : '' }
  }
  const title = typeof data.title === 'string' && data.title ? data.title : 'Hauntcast Weather'
  const options = {
    body: typeof data.body === 'string' ? data.body : '',
    // One notification per place: a newer one replaces the older instead of piling up.
    tag: typeof data.tag === 'string' ? data.tag : undefined,
    icon: '/rambiku-mark.png',
    badge: '/rambiku-mark.png',
    data: { url: typeof data.url === 'string' ? data.url : '/' },
  }
  event.waitUntil(self.registration.showNotification(title, options))
})

self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  // Only same-origin paths: the payload cannot send the user to another site.
  const raw = event.notification.data && event.notification.data.url
  const path = typeof raw === 'string' && raw.startsWith('/') && !raw.startsWith('//') ? raw : '/'
  const target = new URL(path, self.location.origin).href
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((windows) => {
      for (const client of windows) {
        if (client.url.startsWith(self.location.origin) && 'focus' in client) {
          if ('navigate' in client) return client.navigate(target).then((c) => (c || client).focus())
          return client.focus()
        }
      }
      return self.clients.openWindow(target)
    }),
  )
})