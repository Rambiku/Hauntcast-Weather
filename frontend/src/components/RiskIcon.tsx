import type { Level } from '../types/api'
import styles from './RiskIcon.module.css'

/**
 * One icon per risk level: 0 shield with a check, 1 information, 2 warning
 * triangle, 3 stop sign, 4 emergency beacon. Decorative only: the level number
 * and name are always written next to it.
 */
export function RiskIcon({ level, animated = true }: { level: Level; animated?: boolean }) {
  return (
    <svg
      className={`${styles.icon} ${animated ? styles.animated : ''}`}
      viewBox="0 0 100 100"
      data-icon={level}
      aria-hidden="true"
      focusable="false"
    >
      {level === 0 && (
        <g>
          <path d="M50 8 L84 20 V48 C84 70 68 86 50 94 C32 86 16 70 16 48 V20 Z" fill="currentColor" />
          <path d="M34 50 L46 62 L68 38" stroke="#fff" strokeWidth="8" fill="none" strokeLinecap="round" strokeLinejoin="round" />
        </g>
      )}
      {level === 1 && (
        <g>
          <circle cx="50" cy="50" r="42" fill="currentColor" />
          <circle cx="50" cy="30" r="6" fill="#fff" />
          <path d="M50 44 V74" stroke="#fff" strokeWidth="9" strokeLinecap="round" />
        </g>
      )}
      {level === 2 && (
        <g>
          <path d="M50 8 L94 88 H6 Z" fill="currentColor" stroke="currentColor" strokeWidth="6" strokeLinejoin="round" />
          <path d="M50 36 V62" stroke="#1f2937" strokeWidth="9" strokeLinecap="round" />
          <circle cx="50" cy="75" r="5.5" fill="#1f2937" />
        </g>
      )}
      {level === 3 && (
        <g>
          <path d="M33 6 H67 L94 33 V67 L67 94 H33 L6 67 V33 Z" fill="currentColor" />
          <path d="M50 26 V58" stroke="#fff" strokeWidth="10" strokeLinecap="round" />
          <circle cx="50" cy="74" r="6.5" fill="#fff" />
        </g>
      )}
      {level === 4 && (
        <g>
          <g className={styles.rays} stroke="currentColor" strokeWidth="6" strokeLinecap="round">
            <path d="M50 4 V14 M18 16 L25 23 M82 16 L75 23 M6 46 H16 M84 46 H94" />
          </g>
          <path d="M26 74 V52 C26 38 37 28 50 28 C63 28 74 38 74 52 V74 Z" fill="currentColor" className={styles.beacon} />
          <rect x="16" y="76" width="68" height="14" rx="4" fill="currentColor" />
          <path d="M40 52 C40 45 44 40 50 40" stroke="#fff" strokeWidth="5" fill="none" strokeLinecap="round" />
        </g>
      )}
    </svg>
  )
}

/** Small flat skull used as a danger mark: the number lit equals the risk level. */
export function SkullMark({ lit }: { lit: boolean }) {
  return (
    <svg className={styles.skull} viewBox="0 0 24 24" data-lit={lit} aria-hidden="true" focusable="false">
      <path
        d="M12 2C6.9 2 3.5 5.5 3.5 10c0 2.6 1.2 4.6 3 5.8V19a1 1 0 0 0 1 1H9v-2h1.5v2h3v-2H15v2h1.5a1 1 0 0 0 1-1v-3.2c1.8-1.2 3-3.2 3-5.8C20.5 5.5 17.1 2 12 2Zm-3.5 7.2a2 2 0 1 1 0 4 2 2 0 0 1 0-4Zm7 0a2 2 0 1 1 0 4 2 2 0 0 1 0-4ZM12 13.6l1.2 2.2h-2.4L12 13.6Z"
        fill="currentColor"
        fillRule="evenodd"
      />
    </svg>
  )
}
