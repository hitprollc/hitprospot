import { Link } from 'react-router-dom'
import { api } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { dateTime } from '../lib/format'
import { useToast } from '../lib/toast'
import { Badge, Button, Card, Field, Input, Toggle } from './ui'

const COLOR: Record<string, 'green' | 'red' | 'gray'> = { sent: 'green', failed: 'red', skipped: 'gray' }

/** Réglages des alertes WhatsApp + journal des derniers envois. */
export default function NotificationSettings({ value, onChange }: { value: any; onChange: (v: any) => void }) {
  const { t, lang } = useI18n()
  const toast = useToast()
  const { data: log, reload } = useFetch<any[]>('/api/notifications?limit=15')
  const up = (k: string, v: any) => onChange({ ...value, [k]: v })
  const num = (k: string) => <Input type="number" min={0} value={value[k]} onChange={(e) => up(k, Number(e.target.value))} />
  const sendReport = async () => {
    try {
      const r = await api<any>('/api/notifications/daily-report', { method: 'POST' })
      toast(r.errors.length ? r.errors[0] : `${t('ns_sent')} (${r.sent})`, r.errors.length ? 'err' : undefined); reload()
    } catch (e: any) { toast(e.message, 'err') }
  }
  return (
    <Card title={t('notifications')} action={<Button size="sm" variant="secondary" onClick={sendReport}>{t('notif_send_report')}</Button>}>
      <p className="mb-4 text-xs text-slate-500"><Link className="text-brand-600 underline" to="/integrations">{t('notif_wa_setup')}</Link></p>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="sm:col-span-2"><Toggle checked={value.enabled} onChange={(v) => up('enabled', v)} label={t('notif_enabled')} /></div>
        <Toggle checked={value.router_down} onChange={(v) => up('router_down', v)} label={t('notif_router_down')} />
        <Field label={t('notif_router_down_minutes')}>{num('router_down_minutes')}</Field>
        <Toggle checked={value.router_up} onChange={(v) => up('router_up', v)} label={t('notif_router_up')} />
        <div />
        <Toggle checked={value.saturation} onChange={(v) => up('saturation', v)} label={t('notif_saturation')} />
        <Field label={t('notif_cooldown')}>{num('saturation_cooldown_minutes')}</Field>
        <Field label={t('notif_saturation_cpu')}>{num('saturation_cpu')}</Field>
        <Field label={t('notif_saturation_clients')}>{num('saturation_clients')}</Field>
        <Toggle checked={value.daily_report} onChange={(v) => up('daily_report', v)} label={t('notif_daily_report')} />
        <Field label={t('notif_daily_hour')}><Input type="number" min={0} max={23} value={value.daily_report_hour} onChange={(e) => up('daily_report_hour', Number(e.target.value))} /></Field>
        <div className="sm:col-span-2"><Toggle checked={!!value.customer_codes} onChange={(v) => up('customer_codes', v)} label={t('notif_customer_codes')} />
          <p className="mt-1 text-xs text-slate-500">{t('notif_customer_codes_help')}</p></div>
      </div>
      {log && log.length > 0 && <div className="mt-5 border-t border-slate-100 pt-4 dark:border-slate-800">
        <div className="mb-2 text-sm font-semibold">{t('notif_log')}</div>
        <div className="space-y-2">{log.map((n) => (
          <div key={n.id} className="flex items-start justify-between gap-3 text-xs">
            <div className="min-w-0"><div className="truncate">{n.message}</div>
              <div className="text-slate-400">{dateTime(n.created_at, lang)} · {n.kind}{n.recipient ? ` · ${n.recipient}` : ''}{n.error ? ` · ${n.error}` : ''}</div></div>
            <Badge color={COLOR[n.status] ?? 'gray'}>{t('ns_' + n.status)}</Badge>
          </div>))}</div>
      </div>}
    </Card>
  )
}
