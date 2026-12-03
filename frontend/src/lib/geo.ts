const EARTH_RADIUS_KM = 6371

function toRad(deg: number): number {
  return (deg * Math.PI) / 180
}

/** Great-circle distance in km between two points (Haversine). */
export function haversineKm(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const dLat = toRad(lat2 - lat1)
  const dLon = toRad(lon2 - lon1)
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2
  return EARTH_RADIUS_KM * 2 * Math.asin(Math.sqrt(Math.min(1, Math.max(0, a))))
}

/**
 * Accuracy text that never claims more precision than the device reports:
 * 5 m steps under 100 m, 50 m steps under 1 km, then 0.1 km.
 */
export function formatAccuracy(meters: number): string {
  if (!Number.isFinite(meters) || meters < 0) return ''
  if (meters < 100) return `\u00b1 ${Math.max(5, Math.round(meters / 5) * 5)} m`
  if (meters < 1000) return `\u00b1 ${Math.round(meters / 50) * 50} m`
  return `\u00b1 ${(Math.round(meters / 100) / 10).toFixed(1)} km`
}
