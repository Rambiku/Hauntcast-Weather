import type { Level } from '../types/api'
import { useTranslation } from '../hooks/useTranslation'
import styles from './HazardScene.module.css'

interface HazardSceneProps {
  hazard: string
  level: Level
  /** Optional caption override, e.g. "High temperatures" for an estimated heat alert. */
  label?: string
}

/**
 * Phase 1: a single emoji per hazard, no animation.
 *
 * Phase 2 (M6) swaps the inside of this component for the animation found in
 * `src/animations/<slug>/` (exact slug from .kiro/steering/hazards.md), with
 * this emoji as the static fallback when no animation exists. The prop
 * contract (`hazard`, `level`) must not change.
 */
const HAZARD_EMOJI: Record<string, string> = {
  lluvia_intensa: '🌧️',
  huayco: '🏔️',
  inundacion: '🌊',
  tormenta_electrica: '⛈️',
  granizo: '🧊',
  deslizamiento: '⛰️',
  helada: '🥶',
  ola_calor: '🌡️',
  radiacion_uv: '☀️',
  nevada: '❄️',
  friaje: '🌬️',
  viento_fuerte: '💨',
  ciclon_tropical: '🌀',
  tornado: '🌪️',
  oleaje: '🌊',
  tsunami: '🌊',
  sismo: '🫨',
  incendio_forestal: '🔥',
  volcan: '🌋',
  niebla: '🌫️',
  polvo: '🌵',
  calidad_aire: '😷',
  sequia: '🏜️',
}

const FALLBACK_EMOJI = '⚠️'

export function HazardScene({ hazard, level, label }: HazardSceneProps) {
  const { t } = useTranslation()
  const emoji = HAZARD_EMOJI[hazard] ?? FALLBACK_EMOJI
  const known = hazard in HAZARD_EMOJI
  const name = label ?? (known ? t(`hazard.${hazard}`) : hazard)

  return (
    // `motionSafe` is the hook Phase 2 uses to honour prefers-reduced-motion.
    <figure className={`${styles.scene} ${styles.motionSafe}`} data-level={level}>
      <span className={styles.emoji} aria-hidden="true" data-testid="hazard-emoji">
        {emoji}
      </span>
      <figcaption className={styles.caption}>{name}</figcaption>
    </figure>
  )
}
