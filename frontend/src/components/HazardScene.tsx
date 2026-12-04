import type { Level } from '../types/api'
import { useTranslation } from '../hooks/useTranslation'
import { hasHazardArt } from '../lib/sceneSlugs'
import { HazardArt } from './HazardArt'
import styles from './HazardScene.module.css'

interface HazardSceneProps {
  hazard: string
  level: Level
  /** Optional caption override, e.g. "High temperatures" for an estimated heat alert. */
  label?: string
}

/**
 * M6: an animated illustration per hazard (see HazardArt), with this emoji as
 * the static fallback when a hazard has no scene yet. The prop contract
 * (`hazard`, `level`) must not change.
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
  const animated = hasHazardArt(hazard)

  return (
    // `motionSafe` keeps every animation off for users who ask for reduced motion.
    <figure className={`${styles.scene} ${styles.motionSafe}`} data-level={level}>
      {animated ? (
        <span className={styles.art} role="img" aria-label={t(`scene.${hazard}`)}>
          <HazardArt hazard={hazard} />
        </span>
      ) : (
        <span className={styles.emoji} aria-hidden="true" data-testid="hazard-emoji">
          {emoji}
        </span>
      )}
      <figcaption className={styles.caption}>{name}</figcaption>
    </figure>
  )
}
