import { useEffect, useState } from 'react'
import { useI18n } from '../lib/i18nContext'
import { Button } from './ui'

type PromptEvent = Event & { prompt: () => Promise<void>; userChoice: Promise<{ outcome: string }> }

const standalone = () => window.matchMedia?.('(display-mode: standalone)').matches || (navigator as any).standalone === true
const ios = () => /iphone|ipad|ipod/i.test(navigator.userAgent)

/** Bouton « Installer l'application » (Android/Chrome) ou consigne iPhone (Partager → Sur l'écran d'accueil). */
export default function InstallApp() {
  const { t } = useI18n()
  const [evt, setEvt] = useState<PromptEvent | null>(null)
  const [hidden, setHidden] = useState(() => standalone() || localStorage.getItem('hps_install_hide') === '1')
  useEffect(() => {
    const on = (e: Event) => { e.preventDefault(); setEvt(e as PromptEvent) }
    window.addEventListener('beforeinstallprompt', on)
    return () => window.removeEventListener('beforeinstallprompt', on)
  }, [])
  if (hidden || (!evt && !ios())) return null
  const hide = () => { localStorage.setItem('hps_install_hide', '1'); setHidden(true) }
  return (
    <div className="mb-4 flex flex-wrap items-center gap-3 rounded-2xl border border-brand-200 bg-brand-50 p-3 text-sm dark:border-brand-900 dark:bg-brand-900/20">
      <img src="/icons/icon-192.png" alt="" className="h-9 w-9 rounded-xl" />
      <div className="min-w-0 flex-1">{evt ? t('pwa_install_help') : t('pwa_ios_help')}</div>
      {evt && <Button size="sm" onClick={async () => { await evt.prompt(); const r = await evt.userChoice; if (r.outcome === 'accepted') hide(); setEvt(null) }}>{t('pwa_install')}</Button>}
      <Button size="sm" variant="ghost" onClick={hide}>×</Button>
    </div>
  )
}
