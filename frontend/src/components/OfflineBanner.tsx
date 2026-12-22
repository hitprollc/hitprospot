import { useEffect, useState } from 'react'
import { useI18n } from '../lib/i18nContext'

/** Bandeau visible quand l'appareil n'a plus Internet (les ventes nécessitent le serveur). */
export default function OfflineBanner() {
  const { t } = useI18n()
  const [online, setOnline] = useState(() => navigator.onLine)
  useEffect(() => {
    const up = () => setOnline(true)
    const down = () => setOnline(false)
    window.addEventListener('online', up)
    window.addEventListener('offline', down)
    return () => { window.removeEventListener('online', up); window.removeEventListener('offline', down) }
  }, [])
  if (online) return null
  return <div className="bg-rose-600 px-4 py-1.5 text-center text-xs font-medium text-white">{t('pwa_offline')}</div>
}
