import { Route, Routes } from 'react-router-dom'
import { LanguageToggle } from './components/LanguageToggle'
import { useTranslation } from './hooks/useTranslation'
import { AlertDetailScreen } from './screens/AlertDetailScreen'
import { MainScreen } from './screens/MainScreen'
import styles from './App.module.css'

export default function App() {
  const { t } = useTranslation()
  return (
    <div className={styles.shell}>
      <header className={styles.header}>
        <div>
          <h1 className={styles.title}>{t('app.title')}</h1>
          <p className={styles.tagline}>{t('app.tagline')}</p>
        </div>
        <LanguageToggle />
      </header>
      <main className={styles.main}>
        <Routes>
          <Route path="/" element={<MainScreen />} />
          <Route path="/alert/:id" element={<AlertDetailScreen />} />
          <Route path="*" element={<MainScreen />} />
        </Routes>
      </main>
    </div>
  )
}
