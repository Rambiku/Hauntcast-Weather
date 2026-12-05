import { useEffect } from 'react'
import { Route, Routes, useLocation as useRoute } from 'react-router-dom'
import logoUrl from './assets/rambiku-logo.png'
import { Cracks, WeatherEffects } from './components/WeatherEffects'
import { LanguageToggle } from './components/LanguageToggle'
import { PlaceNotices } from './components/PlaceNotices'
import { ScrollingBackground } from './components/ScrollingBackground'
import { useBackgroundMotion } from './hooks/useBackgroundMotion'
import { useTranslation } from './hooks/useTranslation'
import { useAtmosphere } from './lib/atmosphere'
import { demoParams } from './lib/demo'
import { AlertDetailScreen } from './screens/AlertDetailScreen'
import { MainScreen } from './screens/MainScreen'
import { ScenesScreen } from './screens/ScenesScreen'
import styles from './App.module.css'

export default function App() {
  const { t } = useTranslation()
  const motion = useBackgroundMotion()
  const atmosphere = useAtmosphere()
  const demo = demoParams()
  const quake = atmosphere.mood === 'quake' && !motion.paused
  const { pathname } = useRoute()

  // A new page (alert detail, gallery) opens at the top, not where the last one was scrolled.
  useEffect(() => {
    document.documentElement.scrollTop = 0
  }, [pathname])

  // Reduced motion also freezes the hazard illustrations and risk icons.
  useEffect(() => {
    document.documentElement.dataset.calm = motion.paused ? 'true' : 'false'
  }, [motion.paused])

  // The whole interface takes the colors of the featured hazard (index.css).
  useEffect(() => {
    document.documentElement.dataset.theme = atmosphere.theme
  }, [atmosphere.theme])

  return (
    <>
      <ScrollingBackground paused={motion.paused} mood={atmosphere.mood} intensity={atmosphere.intensity} />
      <WeatherEffects atmosphere={atmosphere} paused={motion.paused} />
      {/* An earthquake alert hits once when it appears: the page jolts and the glass cracks, then settles. */}
      {quake && atmosphere.intensity >= 2 && (
        <div key={`impact-${atmosphere.intensity}`} className={styles.impact} aria-hidden="true">
          <Cracks intensity={atmosphere.intensity} />
        </div>
      )}
      <div className={`${styles.shell} ${quake ? styles.jolt : ''}`}>
        {demo && (
          <p className={styles.demo} role="status" data-testid="demo-banner">
            {t('demo.banner')}
          </p>
        )}
        <header className={styles.header}>
          <div className={styles.brand}>
            <img src={logoUrl} alt="Rambiku" className={styles.logo} />
            <div className={styles.brandText}>
              <h1 className={styles.title}>{t('app.title')}</h1>
              <p className={styles.tagline}>{t('app.tagline')}</p>
            </div>
          </div>
          <div className={styles.controls}>
            {/* With reduced motion nothing ever moves, so there is nothing to toggle. */}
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
        {/* Saved-place notices: in the shell, so they show on the dashboard, the detail and /scenes. */}
        <PlaceNotices />
        <main className={styles.main}>
          <Routes>
            <Route path="/" element={<MainScreen />} />
            <Route path="/alert/:id" element={<AlertDetailScreen />} />
            <Route path="/scenes" element={<ScenesScreen />} />
            <Route path="*" element={<MainScreen />} />
          </Routes>
        </main>
      </div>
    </>
  )
}
