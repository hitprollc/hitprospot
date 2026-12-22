import { useState } from 'react'
import { api, setToken } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { useToast } from '../lib/toast'
import { Badge, Button, Card, Field, Input } from './ui'

/** Double authentification (application TOTP) du compte connecté. */
export default function TwoFactor() {
  const { t } = useI18n()
  const toast = useToast()
  const { data: st, reload } = useFetch<{ enabled: boolean; recovery_left: number }>('/api/auth/2fa')
  const [password, setPassword] = useState('')
  const [code, setCode] = useState('')
  const [setup, setSetup] = useState<{ secret: string; qr_svg: string } | null>(null)
  const [codes, setCodes] = useState<string[] | null>(null)
  const run = async (fn: () => Promise<void>) => { try { await fn() } catch (e: any) { toast(e.message, 'err') } }
  const start = () => run(async () => { setSetup(await api('/api/auth/2fa/setup', { body: { password } })); setPassword('') })
  const enable = () => run(async () => {
    const r = await api<any>('/api/auth/2fa/enable', { body: { code } })
    setToken(r.access_token); setCodes(r.recovery_codes); setSetup(null); setCode(''); reload()
  })
  const disable = () => run(async () => {
    await api('/api/auth/2fa/disable', { body: { password, code } }); setPassword(''); setCode(''); reload(); toast(t('saved'))
  })
  const regen = () => run(async () => {
    const r = await api<any>('/api/auth/2fa/recovery-codes', { body: { password, code } }); setCodes(r.recovery_codes); setPassword(''); setCode(''); reload()
  })
  if (!st) return null
  return (
    <Card title={t('mfa_title')} action={<Badge color={st.enabled ? 'green' : 'gray'}>{st.enabled ? t('mfa_on') : t('mfa_off')}</Badge>}>
      {codes && <div className="mb-4 rounded-xl bg-amber-50 p-3 text-sm text-amber-900 dark:bg-amber-900/30 dark:text-amber-100">
        <p className="mb-2 font-semibold">{t('mfa_codes_save')}</p>
        <div className="grid grid-cols-2 gap-1 font-mono">{codes.map((c) => <span key={c}>{c}</span>)}</div>
        <Button size="sm" variant="secondary" className="mt-3" onClick={() => setCodes(null)}>{t('mfa_codes_done')}</Button>
      </div>}
      {!st.enabled && !setup && <div className="space-y-4">
        <p className="text-sm text-slate-500">{t('mfa_help')}</p>
        <Field label={t('current_password')}><Input type="password" value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
        <Button disabled={!password} onClick={start}>{t('mfa_setup')}</Button>
      </div>}
      {setup && <div className="space-y-4">
        <p className="text-sm text-slate-500">{t('mfa_scan')}</p>
        <div className="mx-auto w-48 rounded-xl bg-white p-2" dangerouslySetInnerHTML={{ __html: setup.qr_svg }} />
        <p className="break-all text-center font-mono text-xs text-slate-500">{setup.secret}</p>
        <Field label={t('mfa_code')}><Input inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code} onChange={(e) => setCode(e.target.value)} /></Field>
        <div className="flex gap-2"><Button variant="secondary" onClick={() => setSetup(null)}>{t('cancel')}</Button><Button disabled={code.length < 6} onClick={enable}>{t('mfa_enable')}</Button></div>
      </div>}
      {st.enabled && <div className="space-y-4">
        <p className="text-sm text-slate-500">{t('mfa_recovery_left')} : <b>{st.recovery_left}</b></p>
        <Field label={t('current_password')}><Input type="password" value={password} onChange={(e) => setPassword(e.target.value)} /></Field>
        <Field label={t('mfa_code')}><Input autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} /></Field>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" disabled={!password || code.length < 6} onClick={regen}>{t('mfa_new_codes')}</Button>
          <Button variant="danger" disabled={!password || code.length < 6} onClick={() => confirm(t('mfa_confirm_disable')) && disable()}>{t('mfa_disable')}</Button>
        </div>
      </div>}
    </Card>
  )
}
