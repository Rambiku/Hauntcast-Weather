import type { CSSProperties } from 'react'
import { LEVEL_META } from '../lib/levels'
import type { Level } from '../types/api'
import styles from './RiskBadge.module.css'

interface RiskBadgeProps {
  level: Level
}

/**
 * Phase 1 risk indicator. Phase 2 (M6) replaces the inside of this component
 * with the Skull Scale. The prop contract must stay exactly `level`: color,
 * label and icon are always derived here, never passed in.
 */
export function RiskBadge({ level }: RiskBadgeProps) {
  const meta = LEVEL_META[level]
  const style = {
    '--badge-color': meta.color,
    '--badge-text': meta.textColor,
  } as CSSProperties

  return (
    <div
      className={styles.badge}
      style={style}
      role="img"
      aria-label={`Risk level ${level}: ${meta.en}`}
      data-testid="risk-badge"
      data-level={level}
    >
      <span className={styles.number} aria-hidden="true">
        {level}
      </span>
      <span className={styles.labels} aria-hidden="true">
        <span className={styles.en}>{meta.en}</span>
        <span className={styles.es}>{meta.es}</span>
      </span>
    </div>
  )
}
