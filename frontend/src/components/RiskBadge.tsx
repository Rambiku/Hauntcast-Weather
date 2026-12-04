import type { CSSProperties, ReactNode } from 'react'
import { useTranslation } from '../hooks/useTranslation'
import { LEVEL_META } from '../lib/levels'
import type { Level } from '../types/api'
import { HazardScene } from './HazardScene'
import { RiskIcon, SkullMark } from './RiskIcon'
import styles from './RiskBadge.module.css'

interface RiskBadgeProps {
  level: Level
  /** The hazard behind this level (the featured alert), named in the card. */
  hazard?: { slug: string; name: string }
  /** Extra content at the bottom of the card, e.g. the other possible risks. */
  children?: ReactNode
}

/**
 * Risk level indicator (0–4). Color, label and icon are always derived from
 * `level` here, never passed in. The level is shown by number + word + icon +
 * color, never by color alone. `hazard` only says which phenomenon causes it.
 */
export function RiskBadge({ level, hazard, children }: RiskBadgeProps) {
  const { t } = useTranslation()
  const meta = LEVEL_META[level]
  const style = {
    '--badge-color': meta.color,
    '--badge-text': meta.textColor,
  } as CSSProperties

  return (
    <section className={styles.wrap} style={style} data-level={level}>
      <p className={styles.kicker}>{t('risk.title')}</p>
      <div
        className={styles.badge}
        style={style}
        role="img"
        aria-label={`Risk level ${level}: ${meta.en}`}
        data-testid="risk-badge"
        data-level={level}
      >
        <span className={styles.icon} aria-hidden="true">
          <RiskIcon level={level} />
        </span>
        <span className={styles.number} aria-hidden="true">
          {level}
        </span>
        <span className={styles.labels} aria-hidden="true">
          <span className={styles.en}>{meta.en}</span>
          <span className={styles.es}>{meta.es}</span>
        </span>
      </div>

      {hazard && (
        <div className={styles.main} data-testid="risk-main">
          {/* The name is written next to it, so the picture is decorative here. */}
          <span className={styles.mainArt} aria-hidden="true">
            <HazardScene hazard={hazard.slug} level={level} label={hazard.name} />
          </span>
          <span className={styles.mainText}>
            <span className={styles.mainKicker}>{t('risk.main')}</span>
            <span className={styles.mainName}>{hazard.name}</span>
          </span>
        </div>
      )}

      {/* Danger marks: one skull per risk level, the rest dimmed. */}
      <div className={styles.skulls} aria-hidden="true" data-testid="risk-skulls">
        {[1, 2, 3, 4].map((n) => (
          <span key={n} className={n <= level ? styles.skullLit : styles.skullDim}>
            <SkullMark lit={n <= level} />
          </span>
        ))}
        <span className={styles.skullsLabel}>{level}/4</span>
      </div>

      <p className={styles.advice} data-testid="risk-advice">
        {t(`risk.advice.${level}`)}
      </p>

      {children}
    </section>
  )
}
