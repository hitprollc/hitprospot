import { useI18n } from '../lib/i18nContext'
import { useFetch } from '../lib/useFetch'
import { dateTime, money } from '../lib/format'
import { Badge, Table, Td } from './ui'

const COLOR: Record<string, 'green' | 'gray' | 'red' | 'blue' | 'amber'> = {
  topup: 'green', purchase: 'blue', sale: 'gray', settlement: 'green', adjustment: 'amber', refund: 'green', renewal: 'blue',
}

export function TxTable({ url }: { url: string }) {
  const { t, lang } = useI18n()
  const { data } = useFetch<{ items: any[] }>(url)
  return (
    <Table head={[t('date'), t('type'), t('account'), 'HTG', t('commission'), t('wallet'), t('balance'), t('note')]} empty={data?.items.length === 0}>
      {data?.items.map((x) => (
        <tr key={x.id}>
          <Td>{dateTime(x.created_at, lang)}</Td>
          <Td><Badge color={COLOR[x.kind] ?? 'gray'}>{t(`tx_${x.kind}`)}</Badge></Td>
          <Td>{t(x.account === 'wallet' ? 'wallet' : 'balance')}</Td>
          <Td className={Number(x.amount_htg) < 0 ? 'text-red-600' : Number(x.amount_htg) > 0 ? 'text-emerald-600' : 'text-slate-400'}>
            {Number(x.amount_htg) > 0 ? '+' : ''}{money(x.amount_htg, 'HTG', lang)}</Td>
          <Td>{Number(x.commission_htg) ? money(x.commission_htg, 'HTG', lang) : '—'}</Td>
          <Td>{money(x.wallet_after, 'HTG', lang)}</Td>
          <Td>{money(x.balance_after, 'HTG', lang)}</Td>
          <Td className="max-w-[16rem] truncate text-slate-500">{x.note}</Td>
        </tr>
      ))}
    </Table>
  )
}
