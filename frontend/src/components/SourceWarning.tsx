import { useTranslation } from '../hooks/useTranslation'
import type { SourceStatus } from '../types/api'
import styles from './SourceWarning.module.css'

interface SourceWarningProps {
  sources: SourceStatus[]
}

/**
 * Persistent, non-blocking notice when any source failed. A failed source must
 * never read as "no alerts" ("never fake calm"), so this is not dismissible.
 */
export function SourceWarning({ sources }: SourceWarningProps) {
  const { t } = useTranslation()
  const failed = sources.filter((s) => !s.ok)
  if (failed.length === 0) return null

  return (
    <div className={styles.banner} role="status" data-testid="source-warning">
      <p className={styles.headline}>⚠ {t('sources.banner')}</p>
      <ul className={styles.list}>
        {failed.map((s) => (
          <li key={s.source}>{t('sources.item', { source: s.source })}</li>
        ))}
      </ul>
    </div>
  )
}
