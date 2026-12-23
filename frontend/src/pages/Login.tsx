import { useState, type FormEvent } from 'react'
import { Navigate } from 'react-router-dom'
import { useAuth } from '../lib/authContext'
import { useI18n, type Lang } from '../lib/i18nContext'
import { Button, Field, Input } from '../components/ui'

export default function Login() {
  const { user, login, loginMfa } = useAuth()
  const { t, lang, setLang } = useI18n()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [mfa, setMfa] = useState<string | null>(null)
  const [code, setCode] = useState('')
  if (user) return <Navigate to="/" replace />
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setErr('')
    try {
      if (mfa !== null) await loginMfa(mfa, code)
      else { const tok = await login(email, password); if (tok !== null) { setMfa(tok); setPassword('') } }
    } catch (e: any) {
      setErr(e.message)
      if (mfa !== null && /expir/i.test(e.message)) { setMfa(null); setCode('') }
    }
    setBusy(false)
  }
  return (
    <div className="grid min-h-full lg:grid-cols-2">
      <div className="relative hidden overflow-hidden bg-slate-950 lg:block">
        <div className="absolute inset-0 bg-[radial-gradient(90%_60%_at_10%_0%,rgb(116_89_245/0.55),transparent_60%),radial-gradient(70%_50%_at_100%_100%,rgb(212_166_42/0.22),transparent_60%)]" />
        <div className="absolute inset-0 opacity-[0.07] [background-image:linear-gradient(rgb(255_255_255)_1px,transparent_1px),linear-gradient(90deg,rgb(255_255_255)_1px,transparent_1px)] [background-size:44px_44px] [mask-image:radial-gradient(ellipse_at_center,black,transparent_75%)]" />
        <div className="relative flex h-full flex-col justify-between p-12 text-white">
          <div className="flex items-center gap-3"><img src="/favicon.svg" className="h-10 w-10 rounded-xl shadow-[0_8px_24px_-8px_rgb(116_89_245/0.9)]" alt="" /><span className="text-lg font-semibold tracking-tight">HitProSpot</span></div>
          <div>
            <div className="mb-5 inline-flex items-center gap-2 rounded-full border border-gold-300/30 bg-gold-400/10 px-3 py-1 text-xs font-medium text-gold-200"><span className="h-1.5 w-1.5 rounded-full bg-gold-400" />Wi-Fi · Starlink · MikroTik</div>
            <h1 className="max-w-lg text-[42px] font-semibold leading-[1.1] tracking-tight [text-wrap:balance]">{t('login_title')}</h1>
            <p className="mt-4 max-w-md text-[15px] leading-relaxed text-slate-300">{t('login_sub')}</p>
          </div>
          <div className="text-xs text-slate-500">MikroTik RouterOS v7 · WireGuard · Starlink</div>
        </div>
      </div>
      <div className="flex items-center justify-center p-6">
        <form onSubmit={submit} className="w-full max-w-sm space-y-4">
          <div className="mb-8 flex items-center gap-3 lg:hidden"><img src="/favicon.svg" className="h-10 w-10" alt="" /><span className="text-lg font-bold">HitProSpot</span></div>
          <h2 className="text-[26px] font-semibold tracking-tight">{t('login')}</h2>
          {err && <div className="rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-700 ring-1 ring-inset ring-rose-600/15 dark:bg-rose-500/10 dark:text-rose-300">{err}</div>}
          {mfa === null ? <>
            <Field label={t('email')}><Input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus /></Field>
            <Field label={t('password')}><Input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required /></Field>
          </> : <>
            <p className="text-sm text-slate-500">{t('mfa_login_help')}</p>
            <Field label={t('mfa_code')}><Input inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} required autoFocus maxLength={11} /></Field>
            <button type="button" className="text-xs text-slate-400" onClick={() => { setMfa(null); setCode(''); setErr('') }}>← {t('email')}</button>
          </>}
          <Button className="w-full" loading={busy}>{t('login')}</Button>
          <div className="flex justify-center gap-2 pt-4 text-xs">
            {(['fr', 'ht', 'en'] as Lang[]).map((l) => (
              <button type="button" key={l} onClick={() => setLang(l)} className={l === lang ? 'font-semibold text-brand-600' : 'text-slate-400'}>{{ fr: 'Français', ht: 'Kreyòl', en: 'English' }[l]}</button>
            ))}
          </div>
        </form>
      </div>
    </div>
  )
}
