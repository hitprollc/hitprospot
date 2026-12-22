import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import QRCode from 'qrcode'
import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { money, planDuration, rate } from '../lib/format'
import { Button, Select } from '../components/ui'
import { openPdf } from '../lib/api'
import { useToast } from '../lib/toast'
import { Icon } from '../components/icons'

export default function PrintBatch() {
  const { id } = useParams()
  const { t, lang, currency } = useI18n()
  const { data: vouchers } = useFetch<any>(`/api/vouchers?batch_id=${id}&size=2000`)
  const { data: plans } = useFetch<any[]>('/api/plans')
  const { data: routers } = useFetch<any[]>('/api/routers')
  const { data: settings } = useFetch<any>('/api/settings')
  const [cols, setCols] = useState(4)
  const [qr, setQr] = useState<Record<number, string>>({})
  const [showQr, setShowQr] = useState(true)
  const [fmt, setFmt] = useState<string | null>(null)
  const toast = useToast()
  const items = (vouchers?.items || []).filter((v: any) => v.status === 'new' || v.status === 'active').reverse()

  useEffect(() => {
    if (!routers || !items.length) return
    let cancel = false
    ;(async () => {
      const out: Record<number, string> = {}
      for (const v of items) {
        const r = routers.find((x) => x.id === v.router_id)
        const url = `http://${r?.hotspot_dns_name || 'wifi.hitprospot.local'}/login?username=${encodeURIComponent(v.code)}&password=${encodeURIComponent(v.password)}`
        out[v.id] = await QRCode.toDataURL(url, { margin: 0, width: 160, errorCorrectionLevel: 'M' })
      }
      if (!cancel) setQr(out)
    })()
    return () => { cancel = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [vouchers, routers])

  const portal = settings?.portal
  const company = settings?.company
  const footer = settings?.voucher?.ticket_footer
  const format = fmt ?? settings?.tickets?.format ?? 'a4'
  const pdf = () => openPdf(`/api/tickets/pdf?batch_id=${id}&fmt=${format}&currency=${currency}&lang=${lang}`, `tickets-${id}.pdf`).catch((e) => toast(e.message, 'err'))
  return (
    <div>
      <div className="no-print mb-6 flex flex-wrap items-center gap-3">
        <Link to="/batches" className="text-sm text-slate-500">← {t('batches')}</Link>
        <div className="flex-1" />
        <span className="text-sm text-slate-500">{items.length} {t('tickets')}</span>
        <Select className="w-auto" value={cols} onChange={(e) => setCols(Number(e.target.value))}>{[3, 4, 5, 6].map((n) => <option key={n} value={n}>{n} / ligne</option>)}</Select>
        <Button variant="secondary" onClick={() => setShowQr(!showQr)}>QR {showQr ? '✓' : '✕'}</Button>
        <Button variant="secondary" onClick={() => window.print()}><Icon name="print" className="h-4 w-4" />{t('print')}</Button>
        <Select className="w-auto" value={format} onChange={(e) => setFmt(e.target.value)}>
          <option value="a4">PDF A4</option><option value="58">PDF {t('thermal')} 58 mm</option><option value="80">PDF {t('thermal')} 80 mm</option></Select>
        <Button onClick={pdf}>{t('pdf')}</Button>
      </div>
      <div className="grid gap-2" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}>
        {items.map((v: any) => {
          const p = plans?.find((x) => x.id === v.plan_id)
          return (
            <div key={v.id} className="break-inside-avoid rounded-xl border border-dashed border-slate-300 bg-white p-2.5 text-slate-900" style={{ pageBreakInside: 'avoid', borderTop: `4px solid ${p?.color || '#4f46e5'}` }}>
              <div className="flex items-center justify-between text-[10px] font-semibold uppercase tracking-wide text-slate-500">
                <span className="truncate">{portal?.title || company?.name}</span><span>{p?.name}</span>
              </div>
              <div className="mt-1 flex items-center gap-2">
                {showQr && qr[v.id] && <img src={qr[v.id]} className="h-14 w-14 shrink-0" alt="" />}
                <div className="min-w-0">
                  <div className="font-mono text-lg font-bold leading-tight tracking-widest">{v.code}</div>
                  {v.password !== v.code && <div className="font-mono text-[11px]">{t('password')}: {v.password}</div>}
                  <div className="text-[10px] text-slate-500">{p && `${planDuration(p.validity_seconds, t)} · ${rate(p.rate_down)}`}</div>
                  <div className="text-sm font-bold">{money(currency === 'USD' ? v.price_usd : v.price_htg, currency, lang)}</div>
                </div>
              </div>
              <div className="mt-1 truncate text-center text-[9px] text-slate-400">{footer}{company?.phone && ` · ${company.phone}`}</div>
            </div>
          )
        })}
      </div>
    </div>
  )
}
