import { api } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { useToast } from '../lib/toast'
import { Card, Toggle } from './ui'

/** Itinérance : un code acheté sur un site marche aussi sur les autres (transfert du temps restant). */
export default function RoamingSettings() {
  const { t } = useI18n()
  const toast = useToast()
  const { data, reload } = useFetch<any>('/api/settings')
  const cfg = data?.roaming
  if (!cfg) return null
  const save = async (enabled: boolean) => {
    try { await api('/api/settings/roaming', { method: 'PUT', body: { enabled } }); reload(); toast(t('roam_saved')) } catch (e: any) { toast(e.message, 'err') }
  }
  return (
    <Card title={t('roam_title')}>
      <Toggle checked={!!cfg.enabled} onChange={save} label={t('roam_enabled')} />
      <p className="mt-3 text-xs text-slate-500">{t('roam_help')}</p>
    </Card>
  )
}
