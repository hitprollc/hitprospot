import { useState } from 'react'
import { api } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { dateTime } from '../lib/format'
import { Badge, Button, Field, Input, Modal, PageHeader, Select, Table, Td, Toggle } from '../components/ui'
import { useToast } from '../lib/toast'
import { Icon } from '../components/icons'

export default function Users() {
  const { t, lang } = useI18n()
  const toast = useToast()
  const { data, reload } = useFetch<any[]>('/api/users')
  const { data: resellers } = useFetch<any[]>('/api/resellers')
  const [form, setForm] = useState<any | null>(null)
  const save = async () => {
    try {
      const { id, email, full_name, password, role, language, is_active, reseller_id } = form
      await api(id ? `/api/users/${id}` : '/api/users', { method: id ? 'PUT' : 'POST', body: { email, full_name, password: password || null, role, language, is_active, reseller_id: role === 'reseller' ? reseller_id : null } })
      setForm(null); reload(); toast(t('saved'))
    } catch (e: any) { toast(e.message, 'err') }
  }
  return (
    <>
      <PageHeader title={t('users')} actions={<Button onClick={() => setForm({ email: '', full_name: '', password: '', role: 'operator', language: 'fr', is_active: true, reseller_id: null })}><Icon name="plus" className="h-4 w-4" />{t('add')}</Button>} />
      <Table head={[t('name'), t('email'), t('role'), t('reseller'), t('last_seen'), '']}>
        {data?.map((u) => (
          <tr key={u.id} className={u.is_active ? '' : 'opacity-50'}>
            <Td className="font-medium">{u.full_name}</Td><Td>{u.email}</Td><Td><div className="flex gap-1"><Badge color={u.role === 'admin' ? 'blue' : 'gray'}>{t('role_' + u.role)}</Badge>{u.totp_enabled && <Badge color="green">2FA</Badge>}</div></Td>
            <Td>{resellers?.find((r) => r.id === u.reseller_id)?.name || '—'}</Td><Td>{dateTime(u.last_login_at, lang)}</Td>
            <Td className="text-right">{u.totp_enabled && <Button size="sm" variant="ghost" onClick={() => confirm(t('mfa_confirm_reset')) && api(`/api/users/${u.id}/reset-2fa`, { method: 'POST' }).then(reload, (e) => toast(e.message, 'err'))}>{t('mfa_reset')}</Button>}<Button size="sm" variant="ghost" onClick={() => setForm({ ...u, password: '' })}>{t('edit')}</Button></Td>
          </tr>
        ))}
      </Table>
      <Modal open={!!form} onClose={() => setForm(null)} title={form?.id ? t('edit') : t('add')}>
        {form && <div className="grid gap-4 sm:grid-cols-2">
          <Field label={t('name')}><Input value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></Field>
          <Field label={t('email')}><Input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></Field>
          <Field label={t('password')} hint={form.id ? t('api_password_hint') : '8+'}><Input type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /></Field>
          <Field label={t('role')}><Select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>{['admin', 'operator', 'reseller'].map((r) => <option key={r} value={r}>{t('role_' + r)}</option>)}</Select></Field>
          {form.role === 'reseller' && <Field label={t('reseller')}><Select value={form.reseller_id ?? ''} onChange={(e) => setForm({ ...form, reseller_id: e.target.value ? Number(e.target.value) : null })}><option value="">—</option>{resellers?.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</Select></Field>}
          <Field label={t('language')}><Select value={form.language} onChange={(e) => setForm({ ...form, language: e.target.value })}><option value="fr">Français</option><option value="ht">Kreyòl</option><option value="en">English</option></Select></Field>
          <div className="flex items-end"><Toggle checked={form.is_active} onChange={(v) => setForm({ ...form, is_active: v })} label={t('active')} /></div>
          <div className="flex justify-end gap-2 sm:col-span-2"><Button variant="secondary" onClick={() => setForm(null)}>{t('cancel')}</Button><Button onClick={save}>{t('save')}</Button></div>
        </div>}
      </Modal>
    </>
  )
}
