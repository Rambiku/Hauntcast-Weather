import { useTranslation } from '../hooks/useTranslation'
import styles from './ErrorState.module.css'

interface ErrorStateProps {
  message: string
  onRetry: () => void
}

/** Shown instead of any risk level when the API fails: never a false "calm". */
export function ErrorState({ message, onRetry }: ErrorStateProps) {
  const { t } = useTranslation()
  return (
    <div className={styles.box} role="alert" data-testid="error-state">
      <h2 className={styles.title}>{t('error.title')}</h2>
      <p>{t('error.detail', { message })}</p>
      <button type="button" className={styles.retry} onClick={onRetry}>
        {t('error.retry')}
      </button>
    </div>
  )
}
