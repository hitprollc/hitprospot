import { useCallback, useEffect, useState } from 'react'
import { api, getToken } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useToast } from '../lib/toast'
import { Button, Card, Field, Input, Select, Textarea, Toggle } from './ui'

/** Personnalisation des tickets imprimés : logo, titre, instructions FR/HT/EN, éléments affichés. */
export default function TicketSettings({ value, onChange }: { value: any; onChange: (v: any) => void }) {
  const { t } = useI18n()
  const toast = useToast()
  const [logoKey, setLogoKey] = useState(0)
  const [hasLogo, setHasLogo] = useState(true)
  const missing = useCallback(() => setHasLogo(false), [])
  const up = (k: string, v: any) => onChange({ ...value, [k]: v })
  const upInstr = (l: string, v: string) => onChange({ ...value, instructions: { ...value.instructions, [l]: v } })

  const upload = (file: File | undefined) => {
    if (!file) return
    if (file.size > 300_000) { toast(t('logo_too_big'), 'err'); return }
    const reader = new FileReader()
    reader.onload = async () => {
      try { await api('/api/tickets/logo', { method: 'PUT', body: { data_url: reader.result } }); setHasLogo(true); setLogoKey((k) => k + 1); toast(t('saved')) } catch (e: any) { toast(e.message, 'err') }
    }
    reader.readAsDataURL(file)
  }
  const removeLogo = async () => {
    try { await api('/api/tickets/logo', { method: 'DELETE' }); setHasLogo(false); setLogoKey((k) => k + 1) } catch (e: any) { toast(e.message, 'err') }
  }

  return (
    <Card title={t('tickets_design')}>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label={t('logo')} hint="PNG / JPEG · 300 Ko" className="sm:col-span-2">
          <div className="flex items-center gap-3">
            {hasLogo && <LogoPreview key={logoKey} onMissing={missing} />}
            <label className="cursor-pointer rounded-lg border border-slate-200 px-3 py-2 text-sm dark:border-slate-700">
              {t('choose_file')}<input type="file" accept="image/png,image/jpeg" className="hidden" onChange={(e) => upload(e.target.files?.[0])} /></label>
            {hasLogo && <Button size="sm" variant="ghost" onClick={removeLogo}>{t('delete')}</Button>}
          </div>
        </Field>
        <Field label={t('ticket_title')} hint={t('ticket_title_hint')}><Input value={value.title} onChange={(e) => up('title', e.target.value)} /></Field>
        <Field label={t('default_format')}><Select value={value.format} onChange={(e) => up('format', e.target.value)}>
          <option value="a4">A4</option><option value="58">{t('thermal')} 58 mm</option><option value="80">{t('thermal')} 80 mm</option></Select></Field>
        <Field label={`${t('a4_columns')}`}><Select value={value.a4_columns} onChange={(e) => up('a4_columns', Number(e.target.value))}>{[2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}</Select></Field>
        <div className="grid grid-cols-2 gap-2 sm:col-span-2">
          <Toggle checked={value.show_qr} onChange={(v) => up('show_qr', v)} label="QR code" />
          <Toggle checked={value.show_price} onChange={(v) => up('show_price', v)} label={t('price')} />
          <Toggle checked={value.show_duration} onChange={(v) => up('show_duration', v)} label={t('validity')} />
          <Toggle checked={value.show_speed} onChange={(v) => up('show_speed', v)} label={t('speed')} />
        </div>
        {(['fr', 'ht', 'en'] as const).map((l) => (
          <Field key={l} label={`${t('instructions')} (${l.toUpperCase()})`} className="sm:col-span-2">
            <Textarea rows={2} value={value.instructions?.[l] ?? ''} onChange={(e) => upInstr(l, e.target.value)} /></Field>))}
      </div>
    </Card>
  )
}

function LogoPreview({ onMissing }: { onMissing: () => void }) {
  const [src, setSrc] = useState<string | null>(null)
  useEffect(() => {
    let url = ''
    fetch('/api/tickets/logo', { headers: { Authorization: `Bearer ${getToken()}` } })
      .then(async (r) => { if (r.ok) { url = URL.createObjectURL(await r.blob()); setSrc(url) } else onMissing() })
      .catch(onMissing)
    return () => { if (url) URL.revokeObjectURL(url) }
  }, [onMissing])
  return src ? <img src={src} className="h-10 max-w-32 rounded object-contain" alt="" /> : null
}
