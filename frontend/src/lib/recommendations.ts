import type { Lang } from '../context/language'
import type { Recommendation, RecommendationPhase } from '../types/api'

/**
 * Actions of one phase in the active language.
 *
 * The API sends the English list and, next to it, `translations.es` with the
 * same order. The language is chosen here, at render time, so switching language
 * updates what is on screen at once, without asking the server again and even when
 * the response comes from a cache. An action with no usable Spanish text (missing,
 * not a string or blank) keeps its English text; the other actions are unaffected.
 * Official provider advice (`official_recommendation`) is never passed through here.
 */
export function localizedActions(
  recommendation: Recommendation | undefined,
  phase: RecommendationPhase,
  lang: Lang,
): string[] {
  const english = recommendation?.[phase] ?? []
  if (lang !== 'es') return english
  const spanish = recommendation?.translations?.es?.[phase]
  if (!Array.isArray(spanish)) return english
  return english.map((action, index) => {
    const translated = spanish[index]
    return typeof translated === 'string' && translated.trim() !== '' ? translated : action
  })
}