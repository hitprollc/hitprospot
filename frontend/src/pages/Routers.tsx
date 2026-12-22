import { useState } from 'react'
import { api, download } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { dateTime, duration } from '../lib/format'
import { Badge, Button, Card, Dot, Field, Input, Modal, PageHeader, Select, Toggle } from '../components/ui'
import { useToast } from '../lib/toast'
import { Icon } from '../components/icons'
import { useAuth } from '../lib/authContext'

const EMPTY = { name: '', site_id: null as number | null, driver: 'routeros', access: null as string | null, host: '', port: 443, use_tls: true, api_username: 'hitprospot', api_password: '', hotspot_server: 'hps-hotspot', hotspot_dns_name: 'wifi.hitprospot.local', timezone: 'America/Port-au-Prince', is_enabled: true, portal: {} }

export default function Routers() {
  const { t, lang } = useI18n()
  const toast = useToast()
  const { user } = useAuth()
  const isAdmin = user?.role === 'admin'
  const { data: routers, reload } = useFetch<any[]>('/api/routers', [], 20000)
  const { data: sites } = useFetch<any[]>('/api/sites')
  const { data: settings } = useFetch<any>('/api/settings')
  const [form, setForm] = useState<any | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [hs, setHs] = useState<any | null>(null)
  const [sec, setSec] = useState<any | null>(null)
  const runAudit = async (r: any) => {
    setSec((x: any) => ({ ...x, loading: true }))
    try { const a = await api<any>(`/api/routers/${r.id}/security-audit`); setSec((x: any) => ({ ...x, loading: false, checks: a.checks })) }
    catch (e: any) { setSec((x: any) => ({ ...x, loading: false })); toast(e.message, 'err') }
  }
  const resetTls = async (r: any) => {
    if (!confirm(t('confirm_tls_reset'))) return
    try { await api(`/api/routers/${r.id}/tls-reset`, { method: 'POST' }); toast(t('saved')); reload() } catch (e: any) { toast(e.message, 'err') }
  }

  const save = async () => {
    try {
      const body = { ...form, api_password: form.api_password || null }
      if (form.id) await api(`/api/routers/${form.id}`, { method: 'PUT', body })
      else await api('/api/routers', { body })
      toast(t('saved')); setForm(null); reload()
    } catch (e: any) { toast(e.message, 'err') }
  }
  const act = async (id: number, action: string, label: string) => {
    setBusy(`${id}-${action}`)
    try {
      const r = await api<any>(`/api/routers/${id}/${action}`, { method: 'POST' })
      if (action === 'test') toast(r.ok ? `OK · ${r.info.identity} · RouterOS ${r.info.version} · ${r.clock.date} ${r.clock.time}` : r.error, r.ok ? 'ok' : 'err')
      else if (action === 'sync') toast(r.error || `${label} : +${r.activated} / -${r.expired + r.removed}`, r.error ? 'err' : 'ok')
      else if (action === 'push-portal') toast(r.errors.length ? r.errors.join(' · ') : `${label} : ${r.pushed.join(', ')}`, r.errors.length ? 'err' : 'ok')
      else { const errs = Object.entries(r.results).filter(([, v]) => v); toast(errs.length ? errs.map(([k, v]) => `${k}: ${v}`).join(' · ') : label, errs.length ? 'err' : 'ok') }
      reload()
    } catch (e: any) { toast(e.message, 'err') }
    setBusy(null)
  }
  const remove = async (id: number) => {
    if (!confirm(t('confirm_delete'))) return
    await api(`/api/routers/${id}`, { method: 'DELETE' }); reload()
  }

  return (
    <>
      <PageHeader title={t('routers')} actions={isAdmin && <Button onClick={() => setForm({ ...EMPTY })}><Icon name="plus" className="h-4 w-4" />{t('add')}</Button>} />
      {settings?.system.deploy_mode === 'local' && <div className="mb-4 rounded-xl bg-sky-50 px-4 py-3 text-sm text-sky-800 dark:bg-sky-500/10 dark:text-sky-200">{t('local_mode_banner')} {settings.system.local_server_ip && <code className="rounded bg-white/60 px-1.5 dark:bg-black/20">{settings.system.local_server_ip}</code>}</div>}
      {settings && settings.system.deploy_mode !== 'local' && !settings.system.wg_configured && <div className="mb-4 rounded-xl bg-amber-50 px-4 py-3 text-sm text-amber-800 dark:bg-amber-500/10 dark:text-amber-200">{t('wg_missing')}</div>}
      <div className="grid gap-4 lg:grid-cols-2">
        {routers?.map((r) => (
          <Card key={r.id}>
            <div className="flex items-start justify-between gap-3">
              <div>
                <div className="flex items-center gap-2 text-base font-semibold"><Dot on={r.online} />{r.name}{r.driver === 'demo' && <Badge color="amber">démo</Badge>}{!r.is_enabled && <Badge>off</Badge>}</div>
                <div className="mt-1 text-xs text-slate-500">{sites?.find((s) => s.id === r.site_id)?.name || '—'} · {r.driver === 'routeros' ? `${r.host}:${r.port}` : t('driver_demo')}</div>
              </div>
              <Badge color={r.online ? 'green' : 'gray'}>{r.online ? t('online') : t('offline')}</Badge>
            </div>
            <div className="mt-4 grid grid-cols-3 gap-3 text-sm">
              <div><div className="text-xs text-slate-500">{t('online_clients')}</div><div className="font-semibold">{r.stats?.active_count ?? '—'}</div></div>
              <div><div className="text-xs text-slate-500">{t('cpu')}</div><div className="font-semibold">{r.stats?.cpu_load != null ? `${r.stats.cpu_load}%` : '—'}</div></div>
              <div><div className="text-xs text-slate-500">{t('version')}</div><div className="truncate font-semibold">{r.stats?.version || '—'}</div></div>
              <div><div className="text-xs text-slate-500">{t('uptime')}</div><div className="font-semibold">{duration(r.stats?.uptime_seconds || 0)}</div></div>
              <div><div className="text-xs text-slate-500">{r.access === 'lan' ? t('access') : t('wg_ip')}</div><div className="font-semibold">{r.access === 'lan' ? t('access_lan') : r.wg_ip || '—'}</div></div>
              <div><div className="text-xs text-slate-500">{t('last_seen')}</div><div className="font-semibold">{dateTime(r.last_seen_at, lang)}</div></div>
            </div>
            {r.driver === 'routeros' && <div className="mt-3 flex items-center gap-2 text-[11px] text-slate-500"><span>🔐 {t('tls_cert')} :</span>
              <span className="truncate font-mono">{r.tls_fingerprint ? `sha256 ${r.tls_fingerprint.slice(0, 16)}…` : t('tls_pending')}</span>
              {isAdmin && r.tls_fingerprint && <button className="shrink-0 underline" onClick={() => resetTls(r)}>{t('tls_reset')}</button>}</div>}
            {r.last_error && <div className="mt-3 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700 dark:bg-rose-500/10 dark:text-rose-300">{r.last_error}</div>}
            <div className="mt-4 flex flex-wrap gap-2">
              <Button size="sm" variant="secondary" loading={busy === `${r.id}-test`} onClick={() => act(r.id, 'test', t('test'))}>{t('test')}</Button>
              <Button size="sm" variant="secondary" loading={busy === `${r.id}-sync`} onClick={() => act(r.id, 'sync', t('sync'))}>{t('sync')}</Button>
              <Button size="sm" variant="secondary" loading={busy === `${r.id}-sync-plans`} onClick={() => act(r.id, 'sync-plans', t('sync_plans'))}>{t('sync_plans')}</Button>
              <Button size="sm" variant="secondary" loading={busy === `${r.id}-push-portal`} onClick={() => act(r.id, 'push-portal', t('push_portal'))}>{t('push_portal')}</Button>
              {isAdmin && r.driver === 'routeros' && <>
                <Button size="sm" variant="secondary" onClick={() => download(`/api/routers/${r.id}/provisioning.rsc`, `hitprospot-${r.id}-${r.access === 'lan' ? 'local' : 'wireguard'}.rsc`).catch((e) => toast(e.message, 'err'))}>{t('provisioning')}</Button>
                <Button size="sm" variant="secondary" onClick={() => setSec({ router: r, checks: null, opts: { lan_interface: 'ether2', isolate: true, block_management: true, block_ipv6: true, disable_fasttrack: true, ttl_detect: true, ttl_enforce: false, conn_limit: 300, mgmt_networks: '' } })}>{t('security')}</Button>
                <Button size="sm" variant="secondary" onClick={() => setHs({ router: r, lan_interface: 'ether2', wan_interface: 'ether1', network_cidr: '10.10.0.0/22', gateway_ip: '10.10.0.1', pool_range: '10.10.0.10-10.10.3.250' })}>{t('hotspot_script')}</Button>
              </>}
              {isAdmin && <Button size="sm" variant="ghost" onClick={() => setForm({ ...EMPTY, ...r, api_password: '' })}>{t('edit')}</Button>}
              {isAdmin && <Button size="sm" variant="dangerGhost" onClick={() => remove(r.id)}>{t('delete')}</Button>}
            </div>
          </Card>
        ))}
      </div>

      {routers && routers.some((r) => r.driver === 'routeros') && (
        <Card title={t('setup_steps')} className="mt-6">
          <ol className="list-decimal space-y-1.5 pl-5 text-sm text-slate-600 dark:text-slate-300">
            <li>{lang === 'en' ? 'Update the hAP ax² to the latest RouterOS v7 (System > Packages > Check for updates).' : lang === 'ht' ? 'Mete hAP ax² la ajou ak dènye RouterOS v7 (System > Packages > Check for updates).' : 'Mettez le hAP ax² à jour en RouterOS v7 récent (System > Packages > Check for updates).'}</li>
            <li>{settings?.system.deploy_mode === 'local' ? t('setup_step_local') : lang === 'en' ? 'Download the provisioning script and paste it in Winbox > New Terminal: it creates the WireGuard tunnel to the VPS and the API user.' : lang === 'ht' ? 'Telechaje script konfigirasyon an epi kole l nan Winbox > New Terminal : li kreye tinèl WireGuard la ak itilizatè API a.' : 'Téléchargez le script de provisionnement et collez-le dans Winbox > New Terminal : il crée le tunnel WireGuard vers le VPS et l’utilisateur API.'}</li>
            <li>{lang === 'en' ? 'Generate the hotspot script for the port connected to the TP-Link EAP225, then paste it.' : lang === 'ht' ? 'Jenere script hotspot la pou pò ki konekte ak TP-Link EAP225 la, epi kole l.' : 'Générez le script hotspot pour le port relié au TP-Link EAP225, puis collez-le.'}</li>
            <li>{lang === 'en' ? 'Click Test, then Push plans and Install portal.' : lang === 'ht' ? 'Klike Teste, apre sa Voye fòfè yo ak Enstale pòtay la.' : 'Cliquez sur Tester, puis Envoyer les forfaits et Installer le portail.'}</li>
          </ol>
        </Card>
      )}

      <Modal open={!!form} onClose={() => setForm(null)} title={form?.id ? t('edit') : t('add')}>
        {form && (
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t('name')} className="sm:col-span-2"><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
            <Field label={t('site')}><Select value={form.site_id ?? ''} onChange={(e) => setForm({ ...form, site_id: e.target.value ? Number(e.target.value) : null })}>
              <option value="">{t('none')}</option>{sites?.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</Select></Field>
            <Field label={t('driver')}><Select disabled={!!form.id} value={form.driver} onChange={(e) => setForm({ ...form, driver: e.target.value })}>
              <option value="routeros">{t('driver_routeros')}</option><option value="demo">{t('driver_demo')}</option></Select></Field>
            {form.driver === 'routeros' && <>
              <Field label={t('access')} className="sm:col-span-2"><Select value={form.access ?? (settings?.system.deploy_mode === 'local' ? 'lan' : 'wireguard')} onChange={(e) => setForm({ ...form, access: e.target.value })}>
                <option value="wireguard">{t('access_wireguard')}</option><option value="lan">{t('access_lan')}</option></Select></Field>
              <Field label={t('host')} hint={(form.access ?? (settings?.system.deploy_mode === 'local' ? 'lan' : 'wireguard')) === 'lan' ? t('host_hint_lan') : t('host_hint')}><Input value={form.host} onChange={(e) => setForm({ ...form, host: e.target.value })} placeholder={(form.access ?? (settings?.system.deploy_mode === 'local' ? 'lan' : 'wireguard')) === 'lan' ? '192.168.88.1' : form.wg_ip || '10.66.0.x'} /></Field>
              <Field label="Port"><Input type="number" value={form.port} onChange={(e) => setForm({ ...form, port: Number(e.target.value) })} /></Field>
              <Field label={t('api_user')}><Input value={form.api_username} onChange={(e) => setForm({ ...form, api_username: e.target.value })} /></Field>
              <Field label={t('password')} hint={t('api_password_hint')}><Input type="password" value={form.api_password} onChange={(e) => setForm({ ...form, api_password: e.target.value })} /></Field>
            </>}
            <Field label={t('hotspot_server')}><Input value={form.hotspot_server} onChange={(e) => setForm({ ...form, hotspot_server: e.target.value })} /></Field>
            <Field label={t('dns_name')}><Input value={form.hotspot_dns_name} onChange={(e) => setForm({ ...form, hotspot_dns_name: e.target.value })} /></Field>
            <Field label={t('timezone')}><Input value={form.timezone} onChange={(e) => setForm({ ...form, timezone: e.target.value })} /></Field>
            <div className="flex flex-col justify-end gap-2">
              {form.driver === 'routeros' && <Toggle checked={form.use_tls} onChange={(v) => setForm({ ...form, use_tls: v })} label="HTTPS (www-ssl)" />}
              <Toggle checked={form.is_enabled} onChange={(v) => setForm({ ...form, is_enabled: v })} label={t('active')} />
            </div>
            <div className="flex justify-end gap-2 sm:col-span-2"><Button variant="secondary" onClick={() => setForm(null)}>{t('cancel')}</Button><Button onClick={save}>{t('save')}</Button></div>
          </div>
        )}
      </Modal>

      <Modal open={!!sec} wide onClose={() => setSec(null)} title={`${t('security')} · ${sec?.router?.name}`}>
        {sec && <div className="space-y-6">
          <div>
            <div className="mb-2 flex items-center justify-between"><h4 className="text-sm font-semibold">{t('security_audit')}</h4>
              <Button size="sm" variant="secondary" loading={sec.loading} onClick={() => runAudit(sec.router)}>{t('run_audit')}</Button></div>
            {sec.checks && <div className="divide-y divide-slate-100 rounded-xl border border-slate-100 text-sm dark:divide-slate-800 dark:border-slate-800">
              {sec.checks.map((c: any) => (
                <div key={c.id} className="flex items-start gap-3 px-3 py-2">
                  <Badge color={c.ok ? 'green' : c.severity === 'critical' ? 'red' : 'amber'}>{c.ok ? t('all_good') : t('to_fix')}</Badge>
                  <div className="min-w-0"><div className="font-medium">{c.title}</div>{c.detail && <div className="text-xs text-slate-500">{c.detail}</div>}</div>
                </div>))}
            </div>}
          </div>
          <div>
            <h4 className="mb-1 text-sm font-semibold">{t('security_script')}</h4>
            <p className="mb-3 text-xs text-slate-500">{t('security_script_hint')}</p>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label={t('lan_if')}><Input value={sec.opts.lan_interface} onChange={(e) => setSec({ ...sec, opts: { ...sec.opts, lan_interface: e.target.value } })} /></Field>
              <Field label={t('conn_limit')}><Input type="number" min={0} value={sec.opts.conn_limit} onChange={(e) => setSec({ ...sec, opts: { ...sec.opts, conn_limit: Number(e.target.value) } })} /></Field>
              <Field label={t('mgmt_networks')} className="sm:col-span-2"><Input placeholder="10.66.0.0/24,192.168.88.0/24" value={sec.opts.mgmt_networks} onChange={(e) => setSec({ ...sec, opts: { ...sec.opts, mgmt_networks: e.target.value.replace(/[^0-9./,]/g, '') } })} /></Field>
              {['isolate', 'block_management', 'block_ipv6', 'disable_fasttrack', 'ttl_detect', 'ttl_enforce'].map((k) => (
                <Toggle key={k} checked={sec.opts[k]} onChange={(v) => setSec({ ...sec, opts: { ...sec.opts, [k]: v } })} label={t('opt_' + k)} />))}
            </div>
            <div className="mt-4 flex justify-end"><Button onClick={() => download(`/api/routers/${sec.router.id}/security-script`, `hitprospot-${sec.router.id}-securite.rsc`, sec.opts).catch((e) => toast(e.message, 'err'))}>{t('download_script')}</Button></div>
          </div>
        </div>}
      </Modal>

      <Modal open={!!hs} onClose={() => setHs(null)} title={`${t('hotspot_script')} · ${hs?.router?.name}`}>
        {hs && (
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={t('lan_if')}><Input value={hs.lan_interface} onChange={(e) => setHs({ ...hs, lan_interface: e.target.value })} /></Field>
            <Field label={t('wan_if')}><Input value={hs.wan_interface} onChange={(e) => setHs({ ...hs, wan_interface: e.target.value })} /></Field>
            <Field label={t('network')}><Input value={hs.network_cidr} onChange={(e) => setHs({ ...hs, network_cidr: e.target.value })} /></Field>
            <Field label={t('gateway')}><Input value={hs.gateway_ip} onChange={(e) => setHs({ ...hs, gateway_ip: e.target.value })} /></Field>
            <Field label={t('pool')} className="sm:col-span-2"><Input value={hs.pool_range} onChange={(e) => setHs({ ...hs, pool_range: e.target.value })} /></Field>
            <div className="flex justify-end sm:col-span-2">
              <Button onClick={() => { const { router, ...body } = hs; download(`/api/routers/${router.id}/hotspot.rsc`, `hitprospot-${router.id}-hotspot.rsc`, body).catch((e) => toast(e.message, 'err')) }}>{t('download_script')}</Button>
            </div>
          </div>
        )}
      </Modal>
    </>
  )
}
