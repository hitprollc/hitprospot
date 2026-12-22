import { useState } from 'react'
import { api } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { Badge, Button, Card, Field, Input, PageHeader, Select } from '../components/ui'
import { useToast } from '../lib/toast'

type Entry = { source: '' | 'env' | 'dashboard'; secret: boolean; kind: string; choices: string[]; value?: any; is_set?: boolean; hint?: string }
type View = Record<string, Record<string, Entry>>
const SECTIONS: { name: string; title: string; test?: boolean }[] = [
  { name: 'general', title: 'sec_general' },
  { name: 'moncash', title: 'MonCash', test: true },
  { name: 'natcash', title: 'NatCash', test: true },
  { name: 'stripe', title: 'Stripe', test: true },
  { name: 'paypal', title: 'PayPal', test: true },
  { name: 'cashapp', title: 'Cash App (Square)', test: true },
  { name: 'zelle', title: 'Zelle', test: true },
  { name: 'whatsapp', title: 'WhatsApp Business (Cloud API)', test: true },
  { name: 'backup', title: 'sec_backup', test: true },
  { name: 'monitoring', title: 'sec_monitoring', test: true },
  { name: 'wireguard', title: 'WireGuard' },
]

function SourceBadge({ s }: { s: Entry['source'] }) {
  const { t } = useI18n()
  return s === 'dashboard' ? <Badge color="blue">{t('src_dashboard')}</Badge> : s === 'env' ? <Badge>{t('src_env')}</Badge> : <Badge color="amber">{t('src_none')}</Badge>
}

function Section({ name, title, test, data, onSaved, publicUrl }: { name: string; title: string; test?: boolean; data: Record<string, Entry>; onSaved: () => void; publicUrl: string }) {
  const { t } = useI18n()
  const toast = useToast()
  const [form, setForm] = useState<Record<string, any>>(() => {
    const f: Record<string, any> = {}
    Object.entries(data).forEach(([k, e]) => { f[k] = e.secret ? '' : e.value ?? '' })
    return f
  })
  const [busy, setBusy] = useState(false)
  const [testing, setTesting] = useState(false)
  const save = async (override?: Record<string, any>) => {
    setBusy(true)
    try {
      const body: Record<string, any> = {}
      Object.entries(data).forEach(([k, e]) => {
        const v = override && k in override ? override[k] : form[k]
        if (e.secret) { if (v !== '' || (override && k in override)) body[k] = v }
        else if (String(v ?? '') !== String(e.value ?? '')) body[k] = v
      })
      if (Object.keys(body).length) await api(`/api/integrations/${name}`, { method: 'PUT', body })
      toast(t('saved')); onSaved()
    } catch (e: any) { toast(e.message, 'err') }
    setBusy(false)
  }
  const runTest = async () => {
    setTesting(true)
    try { const r = await api<any>(`/api/integrations/${name}/test`, { method: 'POST' }); toast(r.message, r.ok ? 'ok' : 'err') } catch (e: any) { toast(e.message, 'err') }
    setTesting(false)
  }
  const help = t(`sec_${name}_help`)
  return (
    <Card title={title.startsWith('sec_') ? t(title) : title} action={<div className="flex gap-2">
      {test && <Button size="sm" variant="secondary" loading={testing} onClick={runTest}>{t('test_connection')}</Button>}
      <Button size="sm" loading={busy} onClick={() => save()}>{t('save')}</Button></div>}>
      {help !== `sec_${name}_help` && <p className="mb-4 text-xs text-slate-500">{help}{name === 'moncash' && <code className="ml-1 rounded bg-slate-100 px-1.5 py-0.5 text-[11px] dark:bg-slate-800">{publicUrl}/api/public/payments/moncash/return</code>}</p>}
      <div className="grid gap-4 sm:grid-cols-2">
        {Object.entries(data).map(([k, e]) => (
          <Field key={k} label={t(`f_${k}`)} className={e.kind === 'url' || e.secret || ['server_public_key', 'instructions', 'recipient', 'recipients'].includes(k) ? 'sm:col-span-2' : ''}>
            <div className="mb-1 flex items-center gap-2"><SourceBadge s={e.source} />{e.secret && e.is_set && <span className="font-mono text-xs text-slate-400">{e.hint}</span>}</div>
            {e.kind === 'choice' ? (
              <Select value={form[k] ?? ''} onChange={(ev) => setForm({ ...form, [k]: ev.target.value })}>{e.choices.map((c) => <option key={c}>{c}</option>)}</Select>
            ) : (
              <div className="flex gap-2">
                <Input type={e.secret ? 'password' : e.kind === 'int' ? 'number' : 'text'} autoComplete="new-password" value={form[k] ?? ''}
                  placeholder={e.secret ? (e.is_set ? t('secret_keep') : '') : e.kind === 'url' ? 'https://…' : ''}
                  onChange={(ev) => setForm({ ...form, [k]: ev.target.value })} />
                {e.source === 'dashboard' && <Button size="sm" variant="dangerGhost" onClick={() => save({ [k]: '' })}>{t('clear')}</Button>}
              </div>
            )}
          </Field>
        ))}
      </div>
    </Card>
  )
}

export default function Integrations() {
  const { t } = useI18n()
  const { data, reload } = useFetch<View>('/api/integrations')
  const publicUrl = data?.general?.public_url?.value || window.location.origin
  return (
    <>
      <PageHeader title={t('integrations')} subtitle={t('integrations_sub')} />
      <div className="grid gap-6 lg:grid-cols-2">
        {data && SECTIONS.map((s) => <Section key={s.name + JSON.stringify(data[s.name])} {...s} data={data[s.name]} onSaved={reload} publicUrl={publicUrl} />)}
      </div>
    </>
  )
}
