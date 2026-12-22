import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '../index.css'
import ClientApp from './ClientApp'

createRoot(document.getElementById('root')!).render(<StrictMode><ClientApp /></StrictMode>)

if ('serviceWorker' in navigator && import.meta.env.PROD) {
  window.addEventListener('load', () => { navigator.serviceWorker.register('/app/sw.js', { scope: '/app/' }).catch(() => undefined) })
}
