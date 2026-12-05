import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import './index.css'
import App from './App.tsx'
import { LanguageProvider } from './context/LanguageContext.tsx'
import { PlacesProvider } from './context/PlacesProvider.tsx'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <LanguageProvider>
      <BrowserRouter>
        <PlacesProvider>
          <App />
        </PlacesProvider>
      </BrowserRouter>
    </LanguageProvider>
  </StrictMode>,
)
