/** WMO weather codes that have a translation (`wmo.<code>`). */
const KNOWN_CODES = new Set([
  0, 1, 2, 3, 45, 48, 51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 71, 73, 75, 77, 80, 81, 82, 85, 86, 95,
  96, 99,
])

/** Translation key for a WMO code, or null when the code is missing or unknown. */
export function weatherCodeKey(code: number | null): string | null {
  return code !== null && KNOWN_CODES.has(code) ? `wmo.${code}` : null
}

export function formatTemp(value: number | null, lang: string): string | null {
  if (value === null || !Number.isFinite(value)) return null
  return `${new Intl.NumberFormat(lang, { maximumFractionDigits: 0 }).format(value)} °C`
}
