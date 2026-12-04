import { useSyncExternalStore } from 'react'
import type { Level, RiskResponse } from '../types/api'

/**
 * The background reacts to what is happening where the user is.
 * A "mood" groups hazards that share the same scenery (rain, quake, heat...),
 * and "ground" adds what reaches the street (a mud flow, floodwater, snow).
 */
export type Mood = 'calm' | 'rain' | 'storm' | 'quake' | 'heat' | 'fire' | 'cold' | 'wind' | 'fog' | 'ash'

/**
 * Color palette of the whole interface (accent, glass tint, text). Finer than
 * the mood: a flood and heavy rain share the rain scenery but not the colors.
 */
export type Theme =
  | 'night'
  | 'rain'
  | 'storm'
  | 'flood'
  | 'mud'
  | 'quake'
  | 'heat'
  | 'uv'
  | 'fire'
  | 'frost'
  | 'fog'
  | 'ash'
  | 'wind'

export type Ground = 'mud' | 'water' | 'snow' | null

export interface Atmosphere {
  mood: Mood
  /** 0–4: how hard the effects hit. Follows the risk level that caused the mood. */
  intensity: Level
  ground: Ground
  theme: Theme
}

export const DEFAULT_ATMOSPHERE: Atmosphere = { mood: 'calm', intensity: 0, ground: null, theme: 'night' }

const HAZARD_GROUND: Record<string, Ground> = {
  huayco: 'mud',
  deslizamiento: 'mud',
  inundacion: 'water',
  tsunami: 'water',
  oleaje: 'water',
  nevada: 'snow',
}

export function groundForHazard(hazard: string): Ground {
  return HAZARD_GROUND[hazard] ?? null
}

/** Hazard slug (see .kiro/steering/hazards.md) → scenery. */
const HAZARD_MOOD: Record<string, Mood> = {
  lluvia_intensa: 'rain',
  huayco: 'rain',
  inundacion: 'rain',
  deslizamiento: 'rain',
  oleaje: 'rain',
  tsunami: 'rain',
  tormenta_electrica: 'storm',
  granizo: 'storm',
  sismo: 'quake',
  volcan: 'ash',
  incendio_forestal: 'fire',
  ola_calor: 'heat',
  radiacion_uv: 'heat',
  sequia: 'heat',
  helada: 'cold',
  nevada: 'cold',
  friaje: 'cold',
  viento_fuerte: 'wind',
  tornado: 'wind',
  ciclon_tropical: 'wind',
  polvo: 'wind',
  niebla: 'fog',
  calidad_aire: 'fog',
}

export function moodForHazard(hazard: string): Mood {
  return HAZARD_MOOD[hazard] ?? 'calm'
}

const HAZARD_THEME: Record<string, Theme> = {
  lluvia_intensa: 'rain',
  huayco: 'mud',
  deslizamiento: 'mud',
  inundacion: 'flood',
  tsunami: 'flood',
  oleaje: 'flood',
  tormenta_electrica: 'storm',
  granizo: 'storm',
  sismo: 'quake',
  volcan: 'ash',
  incendio_forestal: 'fire',
  ola_calor: 'heat',
  sequia: 'heat',
  radiacion_uv: 'uv',
  helada: 'frost',
  nevada: 'frost',
  friaje: 'frost',
  viento_fuerte: 'wind',
  tornado: 'wind',
  ciclon_tropical: 'wind',
  polvo: 'wind',
  niebla: 'fog',
  calidad_aire: 'fog',
}

const MOOD_THEME: Record<Mood, Theme> = {
  calm: 'night',
  rain: 'rain',
  storm: 'storm',
  quake: 'quake',
  heat: 'heat',
  fire: 'fire',
  cold: 'frost',
  wind: 'wind',
  fog: 'fog',
  ash: 'ash',
}

export function themeForHazard(hazard: string): Theme {
  return HAZARD_THEME[hazard] ?? MOOD_THEME[moodForHazard(hazard)]
}

/** Scenery from the current WMO weather code, used when there is no alert. */
export function moodForWeather(code: number | null): Mood {
  if (code === null) return 'calm'
  if (code >= 95) return 'storm'
  if (code === 45 || code === 48) return 'fog'
  if ((code >= 71 && code <= 77) || code === 85 || code === 86) return 'cold'
  if ((code >= 51 && code <= 67) || (code >= 80 && code <= 82)) return 'rain'
  return 'calm'
}

/**
 * The featured alert (the backend already sorts by priority) decides the mood.
 * Without alerts, the real weather sets a soft version of it (intensity 1).
 */
export function deriveAtmosphere(risk: RiskResponse): Atmosphere {
  const top = risk.alerts[0]
  if (top) {
    const mood = moodForHazard(top.hazard)
    if (mood !== 'calm') {
      return {
        mood,
        intensity: risk.overall_level,
        ground: groundForHazard(top.hazard),
        theme: themeForHazard(top.hazard),
      }
    }
  }
  const weatherMood = moodForWeather(risk.current_weather?.weather_code ?? null)
  if (weatherMood !== 'calm') {
    return { mood: weatherMood, intensity: 1, ground: null, theme: MOOD_THEME[weatherMood] }
  }
  return { mood: 'calm', intensity: risk.overall_level, ground: null, theme: 'night' }
}

// --- Tiny shared store: MainScreen writes, the background in App reads. ---

let current: Atmosphere = DEFAULT_ATMOSPHERE
const listeners = new Set<() => void>()

export function setAtmosphere(next: Atmosphere): void {
  if (
    next.mood === current.mood &&
    next.intensity === current.intensity &&
    next.ground === current.ground &&
    next.theme === current.theme
  ) {
    return
  }
  current = next
  listeners.forEach((l) => l())
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function useAtmosphere(): Atmosphere {
  return useSyncExternalStore(subscribe, () => current, () => current)
}
