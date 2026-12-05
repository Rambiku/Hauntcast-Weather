/**
 * Backend origin for production builds (`VITE_API_BASE_URL`), for example
 * `https://hauntcast-api.onrender.com`. In development it stays empty because the
 * Vite proxy forwards `/api` to Django.
 */
export function normalizeApiBase(raw: string | undefined): string {
  return (raw ?? '').trim().replace(/\/+$/, '')
}

/**
 * Why `raw` cannot be the backend origin of a deployed build, or null when it can.
 * Used by vite.config.ts so a Vercel build fails early instead of shipping an app
 * that calls its own (static) host and gets 404 for every request.
 */
export function apiBaseProblem(raw: string | undefined): string | null {
  const value = normalizeApiBase(raw)
  if (!value) return 'VITE_API_BASE_URL is not set'
  let url: URL
  try {
    url = new URL(value)
  } catch {
    return `VITE_API_BASE_URL is not a valid URL: ${value}`
  }
  if (url.protocol !== 'https:') return 'VITE_API_BASE_URL must be an https:// origin'
  if (url.username || url.password) return 'VITE_API_BASE_URL must not contain credentials'
  if (url.pathname !== '/' || url.search || url.hash) {
    return 'VITE_API_BASE_URL must be an origin only (no path, query or hash)'
  }
  return null
}