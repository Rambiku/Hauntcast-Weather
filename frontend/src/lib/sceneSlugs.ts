/** Hazards that have an animated illustration in components/HazardArt.tsx. */
export const SCENE_SLUGS = [
  'sismo',
  'lluvia_intensa',
  'huayco',
  'inundacion',
  'tormenta_electrica',
  'helada',
  'nevada',
  'friaje',
  'ola_calor',
  'radiacion_uv',
  'sequia',
  'viento_fuerte',
  'tornado',
  'ciclon_tropical',
  'incendio_forestal',
  'volcan',
  'niebla',
  'calidad_aire',
] as const

const SET = new Set<string>(SCENE_SLUGS)

export function hasHazardArt(hazard: string): boolean {
  return SET.has(hazard)
}
