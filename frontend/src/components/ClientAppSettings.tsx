import { useState } from 'react'
import { api } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { useToast } from '../lib/toast'
import { Button, Card, Field, Input, Toggle } from './ui'

/** Réglages de l'application client (/app) et de sa version Play Store (TWA). */
export default function ClientAppSettings({ publicUrl }: { publicUrl: string }) {
  const { t } = useI18n()
  const toast = useToast()
  const { data, reload } = useFetch<any>('/api/settings')
  const [edit, setEdit] = useState<any | null>(null)
  const cfg = edit ?? data?.client_app
  if (!cfg) return null
  const set = (k: string, v: any) => setEdit({ ...cfg, [k]: v })
  const save = async () => {
    try { await api('/api/settings/client_app', { method: 'PUT', body: cfg }); setEdit(null); reload(); toast(t('saved')) } catch (e: any) { toast(e.message, 'err') }
  }
  const url = `${publicUrl.replace(/\/$/, '')}/app/`
  return (
    <Card title={t('ca_title')} action={<a className="text-sm text-brand-600 underline" href="/app/" target="_blank" rel="noreferrer">{t('ca_open')}</a>}>
      <p className="mb-4 text-xs text-slate-500">{t('ca_help')} <span className="font-mono">{url}</span></p>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="sm:col-span-2"><Toggle checked={cfg.enabled} onChange={(v) => set('enabled', v)} label={t('ca_enabled')} /></div>
        <Field label={t('ca_warning')} hint={t('ca_warning_hint')}><Input type="number" min={0} max={240} value={cfg.expiry_warning_minutes} onChange={(e) => set('expiry_warning_minutes', Number(e.target.value))} /></Field>
        <Field label={t('ca_support')}><Input inputMode="tel" placeholder="+509…" value={cfg.support_whatsapp} onChange={(e) => set('support_whatsapp', e.target.value)} /></Field>
        <Field label={t('ca_package')} hint="ht.monwifi.app"><Input className="font-mono" value={cfg.android_package} onChange={(e) => set('android_package', e.target.value)} /></Field>
        <Field label={t('ca_sha')} hint={t('ca_sha_hint')}><Input className="font-mono text-xs" value={cfg.android_sha256} onChange={(e) => set('android_sha256', e.target.value)} /></Field>
      </div>
      <div className="mt-4 flex justify-end"><Button disabled={!edit} onClick={save}>{t('save')}</Button></div>
    </Card>
  )
}
