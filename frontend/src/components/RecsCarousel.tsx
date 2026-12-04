import { useRef, type KeyboardEvent, type PointerEvent } from 'react'
import { useTranslation } from '../hooks/useTranslation'
import styles from './RecsCarousel.module.css'

interface RecsCarouselProps {
  /** Recommendations of the selected phase, in order. */
  items: string[]
  index: number
  onIndexChange: (next: number) => void
}

/** Horizontal distance (px) that counts as a swipe. */
const SWIPE = 40

/**
 * One recommendation per slide: arrows, dots, swipe and the arrow keys move it.
 * It never advances on its own, so nobody loses a step while reading it.
 */
export function RecsCarousel({ items, index, onIndexChange }: RecsCarouselProps) {
  const { t } = useTranslation()
  const startX = useRef<number | null>(null)
  const last = items.length - 1
  const go = (next: number) => onIndexChange(Math.max(0, Math.min(last, next)))

  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key === 'ArrowRight') go(index + 1)
    else if (e.key === 'ArrowLeft') go(index - 1)
    else return
    e.preventDefault()
  }

  const onPointerDown = (e: PointerEvent) => {
    startX.current = e.clientX
  }

  const onPointerUp = (e: PointerEvent) => {
    if (startX.current === null) return
    const dx = e.clientX - startX.current
    startX.current = null
    if (dx <= -SWIPE) go(index + 1)
    else if (dx >= SWIPE) go(index - 1)
  }

  return (
    <div
      className={styles.carousel}
      role="group"
      aria-roledescription={t('recs.carousel')}
      aria-label={t('recs.title')}
      tabIndex={0}
      onKeyDown={onKeyDown}
    >
      <div
        className={styles.viewport}
        onPointerDown={onPointerDown}
        onPointerUp={onPointerUp}
        onPointerCancel={() => (startX.current = null)}
      >
        <ol className={styles.track} style={{ transform: `translateX(${-index * 100}%)` }}>
          {items.map((item, i) => {
            const current = i === index
            return (
              <li
                key={`${i}-${item}`}
                className={styles.slide}
                aria-hidden={!current}
                inert={!current}
                data-testid={current ? 'priority-step' : undefined}
              >
                <span className={styles.number} aria-hidden="true">
                  {i + 1}
                </span>
                <p className={styles.text}>{item}</p>
              </li>
            )
          })}
        </ol>
      </div>

      <div className={styles.controls}>
        <button
          type="button"
          className={styles.arrow}
          aria-label={t('recs.prev')}
          onClick={() => go(index - 1)}
          disabled={index === 0}
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M15 5l-7 7 7 7" />
          </svg>
        </button>

        <div className={styles.dots}>
          {items.map((_, i) => (
            <button
              key={i}
              type="button"
              className={styles.dot}
              aria-label={t('recs.goto', { n: i + 1 })}
              aria-current={i === index ? 'step' : undefined}
              onClick={() => go(i)}
            />
          ))}
        </div>

        <span className={styles.position} aria-live="polite">
          {t('recs.position', { n: index + 1, total: items.length })}
        </span>

        <button
          type="button"
          className={styles.arrow}
          aria-label={t('recs.next')}
          onClick={() => go(index + 1)}
          disabled={index >= last}
        >
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <path d="M9 5l7 7-7 7" />
          </svg>
        </button>
      </div>
    </div>
  )
}
