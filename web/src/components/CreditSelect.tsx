import { useState } from 'react'

import type { Schemas } from '../api/client'

/** 控除の根拠で、税額か仕訳が変わる年分か。免税、簡易課税、特例の年分では変わらない。 */
export const usesCredit = (settings: Schemas['Settings'] | undefined): boolean =>
  settings === undefined ||
  settings.tax_accounting === 'EXCLUDED' ||
  (settings.consumption_tax_method === 'STANDARD' && !settings.consumption_tax_special_code)

/** 仕入の行の、控除の根拠。税額に関係しない年分ではたたみ、自動で決めた値を記録する。 */
export function CreditSelect({
  label,
  empty,
  value,
  isUsed,
  onChange,
}: {
  label: string
  empty: string
  value: string
  isUsed: boolean
  onChange: (value: string) => void
}) {
  const [isOpen, setIsOpen] = useState(false)
  if (!isUsed && !isOpen && value === '')
    return (
      <button type="button" className="link sm" onClick={() => setIsOpen(true)}>
        控除の根拠
      </button>
    )
  return (
    <select
      className="in"
      aria-label={label}
      value={value}
      onChange={(e) => onChange(e.target.value)}
    >
      <option value="">{empty}</option>
      <option value="QUALIFIED">適格請求書あり</option>
      <option value="LEDGER_ONLY">帳簿だけでよい取引</option>
      <option value="TRANSITIONAL">経過措置（適格請求書なし）</option>
      <option value="NONE">控除しない</option>
    </select>
  )
}
