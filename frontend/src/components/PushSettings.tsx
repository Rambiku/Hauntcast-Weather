import { useTranslation } from '../hooks/useTranslation'
import type { UsePushResult } from '../hooks/usePush'
import styles from './SavedPlaces.module.css'

/**
 * Turn alerts on/off for this device. The browser asks for permission only after the click on
 * the button. Every state says what still works: the in-app notices never depend on this.
 */
export function PushSettings({ push, hasPlaces }: { push: UsePushResult; hasPlaces: boolean }) {
  const { t } = useTranslation()
  const { state } = push

  return (
    <div className={styles.push} data-testid="push-settings" data-state={state}>
      <h3 className={styles.pushTitle}>{t('push.title')}</h3>
      <p className={styles.sub}>{t('push.description')}</p>

      {state === 'on' && (
        <>
          <p role="status" data-testid="push-status">
            {t('push.on')}
          </p>
          <button type="button" className={styles.button} onClick={() => void push.disable()}>
            {t('push.disable')}
          </button>
        </>
      )}
      {(state === 'off' || state === 'error') && (
        <>
          {state === 'error' && (
            <p role="alert" data-testid="push-status">
              {t('push.error')}
            </p>
          )}
          <button
            type="button"
            className={styles.button}
            onClick={() => void push.enable()}
            disabled={!hasPlaces}
          >
            {t('push.enable')}
          </button>
        </>
      )}
      {state === 'checking' && (
        <p role="status" data-testid="push-status">
          {t('push.checking')}
        </p>
      )}
      {state === 'working' && (
        <p role="status" data-testid="push-status">
          {t('push.working')}
        </p>
      )}
      {state === 'unsupported' && (
        <p role="status" data-testid="push-status">
          {t('push.unsupported')}
        </p>
      )}
      {state === 'denied' && (
        <p role="status" data-testid="push-status">
          {t('push.denied')}
        </p>
      )}
      {state === 'server-off' && (
        <p role="status" data-testid="push-status">
          {t('push.serverOff')}
        </p>
      )}
    </div>
  )
}