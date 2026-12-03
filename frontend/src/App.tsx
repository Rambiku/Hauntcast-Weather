import { Route, Routes } from 'react-router-dom'
import logoUrl from './assets/rambiku-logo.png'
import { LanguageToggle } from './components/LanguageToggle'
import { ScrollingBackground } from './components/ScrollingBackground'
import { useBackgroundMotion } from './hooks/useBackgroundMotion'
import { useTranslation } from './hooks/useTranslation'
import { AlertDetailScreen } from './screens/AlertDetailScreen'
import { MainScreen } from './screens/MainScreen'
import styles from './App.module.css'

export default function App() {
  const { t } = useTranslation()
  const motion = useBackgroundMotion()

  return (
    <>
      <ScrollingBackground paused={motion.paused} />
      <div className={styles.shell}>
        <header className={styles.header}>
          <div className={styles.brand}>
            <img src={logoUrl} alt="Rambiku" className={styles.logo} />
            <h1 className={styles.title}>{t('app.title')}</h1>
            <p className={styles.tagline}>{t('app.tagline')}</p>
          </div>
          <div className={styles.controls}>
            {/* With reduced motion the background never moves, so there is nothing to toggle. */}
            {!motion.reducedMotion && (
              <button
                type="button"
                className={styles.motion}
                aria-pressed={motion.paused}
                onClick={motion.toggle}
              >
                {motion.paused ? t('background.play') : t('background.pause')}
              </button>
            )}
            <LanguageToggle />
          </div>
        </header>
        <main className={styles.main}>
          <Routes>
            <Route path="/" element={<MainScreen />} />
            <Route path="/alert/:id" element={<AlertDetailScreen />} />
            <Route path="*" element={<MainScreen />} />
          </Routes>
        </main>
      </div>
    </>
  )
}
