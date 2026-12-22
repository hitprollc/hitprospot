import { useEffect, useState } from 'react'
import type { Ctx } from './ClientApp'

type PromptEvent = Event & { prompt: () => Promise<void> }

export default function Help({ t, cfg }: Ctx) {
  const [evt, setEvt] = useState<PromptEvent | null>(null)
  useEffect(() => {
    const on = (e: Event) => { e.preventDefault(); setEvt(e as PromptEvent) }
    window.addEventListener('beforeinstallprompt', on)
    return () => window.removeEventListener('beforeinstallprompt', on)
  }, [])
  const standalone = window.matchMedia?.('(display-mode: standalone)').matches
  const ios = /iphone|ipad|ipod/i.test(navigator.userAgent)
  const wa = (cfg?.support_whatsapp || '').replace(/\D/g, '')
  return (
    <section className="space-y-4">
      <ol className="space-y-3 rounded-2xl bg-white p-5 shadow-sm">
        {(['help_1', 'help_2', 'help_3', 'help_4'] as const).map((k, i) => (
          <li key={k} className="flex gap-3 text-sm"><span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold text-white" style={{ background: 'var(--p)' }}>{i + 1}</span>{t(k)}</li>))}
      </ol>
      {!standalone && evt && <button onClick={() => evt.prompt()} className="w-full rounded-2xl py-3 font-semibold text-white" style={{ background: 'var(--p)' }}>📲 {t('install')}</button>}
      {!standalone && !evt && ios && <p className="rounded-2xl bg-white p-4 text-center text-sm text-slate-600 shadow-sm">📲 {t('install_ios')}</p>}
      {wa && <a href={`https://wa.me/${wa}`} className="block w-full rounded-2xl bg-[#25D366] py-3 text-center font-semibold text-white">💬 {t('support')}</a>}
      <p className="text-center text-xs text-slate-400">{cfg?.company} · <a className="underline" href="/privacy">Privacy</a></p>
    </section>
  )
}
