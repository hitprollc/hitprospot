import { useState } from 'react'
import { api } from '../lib/api'
import { useI18n } from '../lib/i18nContext'
import { useToast } from '../lib/toast'
import { Button, Input } from './ui'

/** Envoie un code au client par WhatsApp (numéro saisi par le vendeur). */
export default function SendWhatsApp({ voucherId }: { voucherId: number }) {
  const { t } = useI18n()
  const toast = useToast()
  const [phone, setPhone] = useState('')
  const [busy, setBusy] = useState(false)
  const send = async () => {
    setBusy(true)
    try {
      await api(`/api/vouchers/${voucherId}/send-whatsapp`, { body: { phone } })
      toast(t('wa_code_sent')); setPhone('')
    } catch (e: any) { toast(e.message, 'err') } finally { setBusy(false) }
  }
  return (
    <div className="flex gap-2">
      <Input inputMode="tel" placeholder={t('wa_customer_phone')} value={phone} onChange={(e) => setPhone(e.target.value)} />
      <Button variant="secondary" disabled={busy || phone.replace(/\D/g, '').length < 8} onClick={send}>WhatsApp</Button>
    </div>
  )
}
