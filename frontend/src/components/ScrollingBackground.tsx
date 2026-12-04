import { useEffect, useState, type CSSProperties } from 'react'
import backgroundUrl from '../assets/arequipa-bg.jpg'
import {
  IMAGE_ASPECT,
  NEAR_STRIP_RATIO,
  computeTiming,
  type Timing,
} from '../lib/backgroundTiming'
import type { Mood } from '../lib/atmosphere'
import styles from './ScrollingBackground.module.css'

function currentTiming(): Timing {
  return computeTiming(window.innerWidth, window.innerHeight)
}

/** Decorative scenery. It carries no information, so it is hidden from assistive technology. */
export function ScrollingBackground({
  paused,
  mood = 'calm',
  intensity = 0,
}: {
  paused: boolean
  /** Featured hazard: recolors the city picture and, in an earthquake, shakes it. */
  mood?: Mood
  intensity?: number
}) {
  const [timing, setTiming] = useState<Timing>(currentTiming)

  useEffect(() => {
    const onResize = () => setTiming(currentTiming())
    window.addEventListener('resize', onResize)
    return () => window.removeEventListener('resize', onResize)
  }, [])

  const style = {
    '--tile-h': `${timing.tileHeight}px`,
    '--tile-w': `${timing.tileHeight * IMAGE_ASPECT}px`,
    '--near-h': `${timing.tileHeight * NEAR_STRIP_RATIO}px`,
    '--far-dur': `${timing.farDuration}s`,
    '--near-dur': `${timing.nearDuration}s`,
    '--amp': `${2 + intensity * 3}px`,
  } as CSSProperties

  const tiles = [0, 1, 2, 3].map((i) => (
    <img
      key={i}
      src={backgroundUrl}
      alt=""
      className={i % 2 === 1 ? styles.flipped : undefined}
      draggable={false}
    />
  ))

  return (
    <div
      className={styles.root}
      style={style}
      data-paused={paused ? 'true' : 'false'}
      data-mood={mood}
      aria-hidden="true"
      data-testid="scrolling-background"
    >
      <div className={`${styles.layer} ${styles.far}`}>
        <div className={styles.track}>{tiles}</div>
      </div>
      <div className={`${styles.layer} ${styles.near}`}>
        <div className={styles.track}>{tiles}</div>
      </div>
      <div className={styles.shade} />
    </div>
  )
}
