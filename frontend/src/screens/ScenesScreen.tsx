import type { CSSProperties } from 'react'
import { Link } from 'react-router-dom'
import { HazardScene } from '../components/HazardScene'
import { RiskIcon, SkullMark } from '../components/RiskIcon'
import { useTranslation } from '../hooks/useTranslation'
import { LEVEL_META } from '../lib/levels'
import { SCENE_SLUGS } from '../lib/sceneSlugs'
import type { Level } from '../types/api'
import styles from './ScenesScreen.module.css'

const LEVELS: Level[] = [0, 1, 2, 3, 4]
/** One card per drawing (several hazards share one, e.g. helada/nevada/friaje). */
const UNIQUE = SCENE_SLUGS.filter(
  (s) => !['nevada', 'friaje', 'sequia', 'tornado', 'ciclon_tropical', 'volcan', 'calidad_aire'].includes(s),
)

/** Every risk level and hazard illustration on one page, for the team and the demo video. */
export function ScenesScreen() {
  const { t, lang } = useTranslation()
  return (
    <div className={styles.screen}>
      <Link to="/" className={styles.back}>
        ← {t('scenes.back')}
      </Link>
      <h2 className={styles.title}>{t('risk.title')}</h2>
      <ol className={styles.levels}>
        {LEVELS.map((l) => (
          <li key={l} style={{ borderColor: LEVEL_META[l].color, '--c': LEVEL_META[l].color } as CSSProperties}>
            <span className={styles.icon}>
              <RiskIcon level={l} />
            </span>
            <strong>
              {l} · {lang === 'es' ? LEVEL_META[l].es : LEVEL_META[l].en}
            </strong>
            <span className={styles.skulls} aria-hidden="true">
              {[1, 2, 3, 4].map((n) => (
                <span key={n} className={n <= l ? styles.lit : styles.dim}>
                  <SkullMark lit={n <= l} />
                </span>
              ))}
            </span>
          </li>
        ))}
      </ol>
      <h2 className={styles.title}>{t('scenes.title')}</h2>
      <ul className={styles.grid}>
        {UNIQUE.map((slug) => (
          <li key={slug}>
            <HazardScene hazard={slug} level={3} />
            <p>{t(`scene.${slug}`)}</p>
          </li>
        ))}
      </ul>
    </div>
  )
}
