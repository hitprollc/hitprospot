import { useState } from 'react'
import { api } from '../lib/api'
import { useAuth } from '../lib/authContext'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { Button, Card, Field, Input, PageHeader, Select } from '../components/ui'
import { useToast } from '../lib/toast'
import TicketSettings from '../components/TicketSettings'
import NotificationSettings from '../components/NotificationSettings'
import TwoFactor from '../components/TwoFactor'
import ClientAppSettings from '../components/ClientAppSettings'
import RoamingSettings from '../components/RoamingSettings'

export default function Settings() {
  const { t } = useI18n()
  const toast = useToast()
  const { user } = useAuth()
  const isAdmin = user?.role === 'admin'
  const { data, reload } = useFetch<any>('/api/settings')
  const [draft, setS] = useState<any>(null)
  const s = draft ?? data
  const [pw, setPw] = useState({ current_password: '', new_password: '' })
  if (!s) return null
  const save = async () => {
    try {
      for (const k of ['company', 'currency', 'voucher', 'tickets', 'notifications']) await api(`/api/settings/${k}`, { method: 'PUT', body: s[k] })
      toast(t('saved')); reload()
    } catch (e: any) { toast(e.message, 'err') }
  }
  const up = (sec: string, k: string, v: any) => setS({ ...s, [sec]: { ...s[sec], [k]: v } })
  const changePw = async () => {
    try { await api('/api/auth/password', { body: pw }); setPw({ current_password: '', new_password: '' }); toast(t('saved')) } catch (e: any) { toast(e.message, 'err') }
  }
  return (
    <>
      <PageHeader title={t('settings')} actions={isAdmin && <Button onClick={save}>{t('save')}</Button>} />
      <div className="grid gap-6 lg:grid-cols-2">
        {isAdmin && <Card title={t('company')}>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t('name')}><Input value={s.company.name} onChange={(e) => up('company', 'name', e.target.value)} /></Field>
            <Field label={t('phone')}><Input value={s.company.phone} onChange={(e) => up('company', 'phone', e.target.value)} /></Field>
            <Field label="WhatsApp"><Input value={s.company.whatsapp} onChange={(e) => up('company', 'whatsapp', e.target.value)} /></Field>
            <Field label={t('location')}><Input value={s.company.address} onChange={(e) => up('company', 'address', e.target.value)} /></Field>
          </div>
        </Card>}
        {isAdmin && <Card title={t('currency')}>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t('default_currency')}><Select value={s.currency.default} onChange={(e) => up('currency', 'default', e.target.value)}><option>HTG</option><option>USD</option></Select></Field>
            <Field label={t('exchange_rate')}><Input type="number" step="0.01" value={s.currency.usd_to_htg} onChange={(e) => up('currency', 'usd_to_htg', Number(e.target.value))} /></Field>
            <Field label={`${t('vouchers')} · ${t('length')}`}><Input type="number" min={4} max={16} value={s.voucher.default_length} onChange={(e) => up('voucher', 'default_length', Number(e.target.value))} /></Field>
            <Field label={`${t('vouchers')} · ${t('charset')}`}><Select value={s.voucher.default_charset} onChange={(e) => up('voucher', 'default_charset', e.target.value)}><option value="digits">{t('cs_digits')}</option><option value="upper">{t('cs_upper')}</option><option value="alnum">{t('cs_alnum')}</option></Select></Field>
            <Field label={t('ticket_footer')} className="sm:col-span-2"><Input value={s.voucher.ticket_footer} onChange={(e) => up('voucher', 'ticket_footer', e.target.value)} /></Field>
          </div>
        </Card>}
        {isAdmin && s.notifications && <NotificationSettings value={s.notifications} onChange={(v) => setS({ ...s, notifications: v })} />}
        {isAdmin && s.tickets && <TicketSettings value={s.tickets} onChange={(v) => setS({ ...s, tickets: v })} />}
        {isAdmin && <Card title="Système">
          <dl className="grid grid-cols-2 gap-3 text-sm">
            <dt className="text-slate-500">URL publique</dt><dd className="font-mono text-xs">{s.system.public_url}</dd>
            <dt className="text-slate-500">WireGuard</dt><dd>{s.system.wg_configured ? `${s.system.wg_endpoint} · ${s.system.wg_network}` : t('not_configured')}</dd>
            <dt className="text-slate-500">Mode démo</dt><dd>{s.system.demo_mode ? 'oui' : 'non'}</dd>
            <dt className="text-slate-500">API</dt><dd><a className="text-brand-600" href="/api/docs" target="_blank">/api/docs</a></dd>
          </dl>
        </Card>}
        <Card title={t('change_password')}>
          <div className="space-y-4">
            <Field label={t('current_password')}><Input type="password" value={pw.current_password} onChange={(e) => setPw({ ...pw, current_password: e.target.value })} /></Field>
            <Field label={t('new_password')} hint="8+"><Input type="password" value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} /></Field>
            <Button onClick={changePw} disabled={pw.new_password.length < 8}>{t('save')}</Button>
          </div>
        </Card>
        <TwoFactor />
        {isAdmin && <RoamingSettings />}
        {isAdmin && <ClientAppSettings publicUrl={s.system?.public_url || location.origin} />}
      </div>
    </>
  )
}
