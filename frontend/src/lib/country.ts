import type { Lang } from '../context/language'

const displayNames = new Map<Lang, Intl.DisplayNames>()

/** Cached per language; undefined when the browser has no Intl.DisplayNames. */
function getDisplayNames(lang: Lang): Intl.DisplayNames | undefined {
  if (typeof Intl === 'undefined' || typeof Intl.DisplayNames !== 'function') return undefined
  let names = displayNames.get(lang)
  if (!names) {
    try {
      names = new Intl.DisplayNames([lang], { type: 'region' })
    } catch {
      return undefined
    }
    displayNames.set(lang, names)
  }
  return names
}

/**
 * Readable country name for an ISO 3166-1 alpha-2 code in the selected
 * language ("PE" -> "Peru" / "Perú"). The API only sends the code, so the
 * conversion happens here. Falls back to the code itself when the browser
 * cannot resolve a name (no Intl.DisplayNames, invalid code, unknown region).
 */
export function countryName(code: string, lang: Lang): string {
  const iso = code.trim().toUpperCase()
  if (!/^[A-Z]{2}$/.test(iso)) return code

  try {
    const name = getDisplayNames(lang)?.of(iso)
    // Some engines echo the code back for regions they do not know.
    return name && name !== iso ? name : iso
  } catch {
    return iso
  }
}
