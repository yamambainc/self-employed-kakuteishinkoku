import type { Schemas } from '../api/client'
import { yen } from '../format'

const INVOICE = {
  QUALIFIED: '適格請求書',
  LEDGER_ONLY: '帳簿だけでよい取引',
  TRANSITIONAL: '経過措置',
  NONE: '控除なし',
}

export function EntryLines({ entry }: { entry: Schemas['JournalEntry'] }) {
  const lines = entry.lines.toSorted(
    (a, b) => Number(a.side === 'CREDIT') - Number(b.side === 'CREDIT') || a.line_no - b.line_no,
  )
  return (
    <table style={{ margin: '8px 0 12px' }}>
      <tbody>
        {lines.map((l, i) => (
          <tr key={l.id}>
            <td className="sub nowrap" style={{ width: 60 }}>
              {lines.findIndex((x) => x.side === l.side) === i
                ? l.side === 'DEBIT'
                  ? '借方'
                  : '貸方'
                : ''}
            </td>
            <td style={{ width: 200 }}>
              {l.account_name}
              {l.tax_parent_line_no !== null && <span className="sub sm"> 自動</span>}
            </td>
            <td className="n" style={{ width: 110 }}>
              {yen(l.amount)}
            </td>
            <td>
              <span className="row" style={{ gap: 6 }}>
                {l.partner_name && <span>{l.partner_name}</span>}
                {l.tax_category_name && <span className="tag">{l.tax_category_name}</span>}
                {l.tax_amount !== null && (
                  <span className="sub sm">
                    {l.gross_amount === l.amount ? 'うち' : `税込 ${yen(l.gross_amount)}、うち`}
                    消費税 {yen(l.tax_amount)}
                  </span>
                )}
                {l.invoice_status && <span className="tag">{INVOICE[l.invoice_status]}</span>}
                {l.tax_date && l.tax_date !== entry.entry_date && (
                  <span className="sub sm">引き渡し {l.tax_date}</span>
                )}
                {l.memo && <span className="sub sm">{l.memo}</span>}
              </span>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}
