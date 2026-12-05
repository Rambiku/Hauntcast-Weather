import type { Level } from '../types/api'

/**
 * Single source of truth for Skull Scale colors and names (see
 * .kiro/steering/hazards.md). Text colors are chosen so every pair meets
 * WCAG AA contrast (>= 4.5:1).
 */
export interface LevelMeta {
  color: string
  textColor: string
  en: string
  es: string
}

export const LEVEL_META: Record<Level, LevelMeta> = {
  0: { color: '#6d28d9', textColor: '#ffffff', en: 'Calm', es: 'Calma' },
  1: { color: '#15803d', textColor: '#ffffff', en: 'Watchful', es: 'Atento' },
  2: { color: '#facc15', textColor: '#1f2937', en: 'Caution', es: 'Precaución' },
  3: { color: '#c2410c', textColor: '#ffffff', en: 'Danger', es: 'Peligro' },
  4: { color: '#b91c1c', textColor: '#ffffff', en: 'Extreme', es: 'Extremo' },
}

/** Name of a level in the active language (Skull Scale names, fixed by the steering). */
export function levelName(level: Level, lang: 'en' | 'es'): string {
  return lang === 'es' ? LEVEL_META[level].es : LEVEL_META[level].en
}

/** Clamp any number to a valid level so a bad payload cannot crash the UI. */
export function toLevel(value: number): Level {
  const n = Math.round(value)
  if (n <= 0) return 0
  if (n >= 4) return 4
  return n as Level
}
