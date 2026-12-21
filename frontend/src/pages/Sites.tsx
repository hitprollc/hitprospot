import { useState } from 'react'
import { api } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { Button, Field, Input, Modal, PageHeader, Table, Td, Textarea } from '../components/ui'
import { useToast } from '../lib/toast'
import { Icon } from '../components/icons'

export default function Sites() {
  const { t } = useI18n()
  const toast = useToast()
  const { data, reload } = useFetch<any[]>('/api/sites')
  const { data: routers } = useFetch<any[]>('/api/routers')
  const [form, setForm] = useState<any | null>(null)
  const save = async () => {
    try {
      await api(form.id ? `/api/sites/${form.id}` : '/api/sites', { method: form.id ? 'PUT' : 'POST', body: { name: form.name, location: form.location, notes: form.notes } })
      setForm(null); reload(); toast(t('saved'))
    } catch (e: any) { toast(e.message, 'err') }
  }
  return (
    <>
      <PageHeader title={t('sites')} actions={<Button onClick={() => setForm({ name: '', location: '', notes: '' })}><Icon name="plus" className="h-4 w-4" />{t('add')}</Button>} />
      <Table head={[t('name'), t('location'), t('routers'), t('notes'), '']} empty={data?.length === 0}>
        {data?.map((s) => (
          <tr key={s.id}>
            <Td className="font-medium">{s.name}</Td><Td>{s.location}</Td>
            <Td>{routers?.filter((r) => r.site_id === s.id).map((r) => r.name).join(', ') || '—'}</Td>
            <Td className="max-w-xs truncate text-slate-500">{s.notes}</Td>
            <Td className="text-right">
              <Button size="sm" variant="ghost" onClick={() => setForm(s)}>{t('edit')}</Button>
              <Button size="sm" variant="dangerGhost" onClick={async () => { if (confirm(t('confirm_delete'))) { await api(`/api/sites/${s.id}`, { method: 'DELETE' }); reload() } }}>{t('delete')}</Button>
            </Td>
          </tr>
        ))}
      </Table>
      <Modal open={!!form} onClose={() => setForm(null)} title={form?.id ? t('edit') : t('add')}>
        {form && <div className="space-y-4">
          <Field label={t('name')}><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
          <Field label={t('location')}><Input value={form.location} onChange={(e) => setForm({ ...form, location: e.target.value })} /></Field>
          <Field label={t('notes')}><Textarea rows={3} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></Field>
          <div className="flex justify-end gap-2"><Button variant="secondary" onClick={() => setForm(null)}>{t('cancel')}</Button><Button onClick={save}>{t('save')}</Button></div>
        </div>}
      </Modal>
    </>
  )
}
