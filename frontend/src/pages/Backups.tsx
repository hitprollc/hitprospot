import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, downloadBinary } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { bytes, dateTime } from '../lib/format'
import { useToast } from '../lib/toast'
import { Badge, Button, Card, Field, Input, Modal, PageHeader, Table, Td, Toggle } from '../components/ui'

const STATUS: Record<string, 'green' | 'amber' | 'red' | 'gray'> = { ok: 'green', partial: 'amber', failed: 'red', running: 'gray' }

function Policy() {
  const { t } = useI18n()
  const toast = useToast()
  const { data: settings, reload } = useFetch<any>('/api/settings')
  const [edit, setEdit] = useState<any | null>(null)
  const cfg = edit ?? settings?.backups
  if (!cfg) return null
  const set = (k: string, v: any) => setEdit({ ...cfg, [k]: v })
  const save = async () => {
    try { await api('/api/settings/backups', { method: 'PUT', body: cfg }); setEdit(null); reload(); toast(t('saved')) } catch (e: any) { toast(e.message, 'err') }
  }
  return (
    <Card title={t('bk_policy')}>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="sm:col-span-2"><Toggle checked={cfg.enabled} onChange={(v) => set('enabled', v)} label={t('bk_daily')} /></div>
        <Field label={t('bk_hour')}><Input type="number" min={0} max={23} value={cfg.hour} onChange={(e) => set('hour', Number(e.target.value))} /></Field>
        <Field label={t('bk_local_days')}><Input type="number" min={1} max={365} value={cfg.local_retention_days} onChange={(e) => set('local_retention_days', Number(e.target.value))} /></Field>
        <div className="flex items-end"><Toggle checked={cfg.s3_enabled} onChange={(v) => set('s3_enabled', v)} label={t('bk_s3')} /></div>
        <Field label={t('bk_s3_days')}><Input type="number" min={1} max={3650} disabled={!cfg.s3_enabled} value={cfg.s3_retention_days} onChange={(e) => set('s3_retention_days', Number(e.target.value))} /></Field>
        <div className="sm:col-span-2 space-y-2">
          <Toggle checked={cfg.include_routers} onChange={(v) => set('include_routers', v)} label={t('bk_routers')} />
          <Toggle checked={cfg.include_secret_key} onChange={(v) => set('include_secret_key', v)} label={t('bk_secret_key')} />
        </div>
      </div>
      <div className="mt-4 flex justify-end"><Button disabled={!edit} onClick={save}>{t('save')}</Button></div>
    </Card>
  )
}

export default function Backups() {
  const { t, lang } = useI18n()
  const toast = useToast()
  const { data, reload } = useFetch<any>('/api/backups')
  const [busy, setBusy] = useState(false)
  const [verify, setVerify] = useState<{ id: number; phrase: string; result?: any } | null>(null)
  const [del, setDel] = useState<{ id: number; password: string } | null>(null)

  const run = async () => {
    setBusy(true)
    try {
      const r = await api<any>('/api/backups/run', { method: 'POST' })
      toast(r.status === 'failed' ? r.error : `${t('bk_done')} : ${r.filename}`, r.status === 'failed' ? 'err' : undefined); reload()
    } catch (e: any) { toast(e.message, 'err') }
    setBusy(false)
  }
  const doVerify = async () => {
    if (!verify) return
    try { setVerify({ ...verify, result: await api(`/api/backups/${verify.id}/verify`, { body: { passphrase: verify.phrase } }) }) } catch (e: any) { toast(e.message, 'err') }
  }
  const doDelete = async () => {
    if (!del) return
    try { await api(`/api/backups/${del.id}/delete`, { body: { password: del.password } }); setDel(null); reload() } catch (e: any) { toast(e.message, 'err') }
  }

  return (
    <>
      <PageHeader title={t('backups')} subtitle={t('bk_sub')} actions={<Button loading={busy} disabled={!data?.passphrase_set} onClick={run}>{t('bk_run')}</Button>} />
      {data && !data.passphrase_set && <div className="mb-4 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200">
        {t('bk_no_phrase')} <Link className="font-medium underline" to="/integrations">{t('integrations')}</Link></div>}

      <div className="grid gap-6 lg:grid-cols-2">
          <Policy />
          <Card title={t('bk_restore')}><p className="text-sm text-slate-500">{t('bk_restore_hint')}</p>
            <pre className="mt-3 whitespace-pre-wrap break-all rounded-lg bg-slate-900 p-3 text-[11px] leading-5 text-slate-100">{`cd /opt/hitprospot
docker compose stop api worker
docker compose run --rm -e HPS_RUN_MIGRATIONS=0 api \\
  python -m app.cli restore /backups/<fichier>.hpsb
docker compose up -d`}</pre></Card>
        <Card title={t('bk_history')} className="lg:col-span-2">
          {data && data.runs.length === 0 && <p className="text-sm text-slate-500">{t('bk_empty')}</p>}
          {data && data.runs.length > 0 && <Table head={[t('date'), t('status'), t('bk_size'), t('bk_where'), '']}>
            {data.runs.map((r: any) => <tr key={r.id}>
              <Td><div className="font-medium">{dateTime(r.created_at, lang)}</div><div className="text-xs text-slate-400">{r.kind === 'auto' ? t('bk_auto') : t('bk_manual')} · {r.filename}</div></Td>
              <Td><Badge color={STATUS[r.status]}>{t('bk_st_' + r.status)}</Badge>{r.error && <div className="mt-1 max-w-sm whitespace-normal break-words text-xs text-slate-500">{r.error}</div>}</Td>
              <Td>{r.size_bytes ? bytes(r.size_bytes) : '—'}</Td>
              <Td className="text-xs">{r.local && <div>{t('bk_local')}</div>}{r.s3_key && <div>S3</div>}{!r.local && !r.s3_key && '—'}</Td>
              <Td><div className="flex justify-end gap-1">
                {r.local && <Button size="sm" variant="secondary" onClick={() => downloadBinary(`/api/backups/${r.id}/download`, r.filename).catch((e) => toast(e.message, 'err'))}>{t('bk_download')}</Button>}
                {r.local && <Button size="sm" variant="ghost" onClick={() => setVerify({ id: r.id, phrase: '' })}>{t('bk_verify')}</Button>}
                <Button size="sm" variant="dangerGhost" onClick={() => setDel({ id: r.id, password: '' })}>{t('delete')}</Button>
              </div></Td>
            </tr>)}
          </Table>}
        </Card>
      </div>

      <Modal open={!!verify} onClose={() => setVerify(null)} title={t('bk_verify')}>
        {verify && <div className="space-y-4">
          <p className="text-sm text-slate-500">{t('bk_verify_hint')}</p>
          <Field label={t('f_passphrase')}><Input type="password" autoComplete="off" value={verify.phrase} onChange={(e) => setVerify({ ...verify, phrase: e.target.value, result: undefined })} /></Field>
          {verify.result && <div className="rounded-xl bg-emerald-50 p-3 text-sm text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200">
            <div className="font-medium">✓ {t('bk_verified')}</div>
            <ul className="mt-2 space-y-0.5 text-xs">{Object.entries(verify.result.files).map(([n, s]: any) => <li key={n}>{n} · {bytes(s)}</li>)}
              {verify.result.secret_key_included && <li>{t('bk_secret_key')}</li>}</ul>
            {Object.entries(verify.result.routers).filter(([, s]) => s !== 'ok').map(([n, s]: any) => <div key={n} className="mt-1 text-xs text-amber-700">{n} : {s}</div>)}
          </div>}
          <div className="flex justify-end gap-2"><Button variant="secondary" onClick={() => setVerify(null)}>{t('cancel')}</Button><Button disabled={!verify.phrase} onClick={doVerify}>{t('bk_verify')}</Button></div>
        </div>}
      </Modal>

      <Modal open={!!del} onClose={() => setDel(null)} title={t('delete')}>
        {del && <div className="space-y-4">
          <p className="text-sm text-slate-500">{t('bk_delete_hint')}</p>
          <Field label={t('password')}><Input type="password" autoComplete="current-password" value={del.password} onChange={(e) => setDel({ ...del, password: e.target.value })} /></Field>
          <div className="flex justify-end gap-2"><Button variant="secondary" onClick={() => setDel(null)}>{t('cancel')}</Button><Button variant="danger" disabled={!del.password} onClick={doDelete}>{t('delete')}</Button></div>
        </div>}
      </Modal>
    </>
  )
}
