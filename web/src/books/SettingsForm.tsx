import type { Schemas } from '../api/client'
import { parseYen, yen } from '../format'

export type Settings = Schemas['Settings']

export const INITIAL: Settings = {
  return_type: 'BLUE',
  consumption_tax_method: 'EXEMPT',
  tax_accounting: 'INCLUDED',
}

const METHODS = [
  ['EXEMPT', '免税'],
  ['SIMPLIFIED', '簡易課税'],
  ['STANDARD', '本則課税'],
] as const

/** 年分の設定の入力欄。 */
export function SettingsFields({
  value,
  year,
  onChange,
}: {
  value: Settings
  year: number
  onChange: (value: Settings) => void
}) {
  const set = (values: Partial<Settings>) => onChange({ ...value, ...values })
  const exempt = value.consumption_tax_method === 'EXEMPT'
  return (
    <>
      <span className="lb">申告の種類</span>
      <span className="row" role="radiogroup" aria-label="申告の種類">
        {(['BLUE', 'WHITE'] as const).map((type) => (
          <label key={type} className="plain">
            <input
              type="radio"
              name="return_type"
              checked={value.return_type === type}
              onChange={() => set({ return_type: type })}
            />
            {type === 'BLUE' ? '青色' : '白色'}
          </label>
        ))}
      </span>
      <span className="lb">消費税</span>
      <span className="row" role="radiogroup" aria-label="消費税">
        {METHODS.map(([method, label]) => (
          <label key={method} className="plain">
            <input
              type="radio"
              name="consumption_tax_method"
              checked={value.consumption_tax_method === method}
              onChange={() =>
                set({
                  consumption_tax_method: method,
                  taxable_from:
                    method === 'EXEMPT' ? null : (value.taxable_from ?? `${year}-01-01`),
                })
              }
            />
            {label}
          </label>
        ))}
      </span>
      {!exempt && (
        <>
          <label htmlFor="taxable-from">課税期間の開始日</label>
          <span className="row">
            <input
              id="taxable-from"
              type="date"
              className="in"
              value={value.taxable_from ?? ''}
              onChange={(e) => set({ taxable_from: e.target.value || null })}
            />
            <span className="sub sm">年の途中で登録した年は、登録日</span>
          </span>
        </>
      )}
      <label htmlFor="base-period-sales">2 年前の課税売上高</label>
      <span className="row">
        <input
          id="base-period-sales"
          className="in num"
          style={{ width: 150 }}
          inputMode="numeric"
          value={value.base_period_sales_amount == null ? '' : yen(value.base_period_sales_amount)}
          onChange={(e) => set({ base_period_sales_amount: parseYen(e.target.value) })}
        />
        <span className="sub sm">免税でよいかの判定に使います。分からなければ空にします</span>
      </span>
      <span className="lb">経理方式</span>
      <span className="sub">税込</span>
      <label htmlFor="registration-no">登録番号</label>
      <span className="row">
        <input
          id="registration-no"
          className="in"
          placeholder="T で始まる 14 文字"
          value={value.invoice_registration_no ?? ''}
          onChange={(e) => set({ invoice_registration_no: e.target.value.trim() || null })}
        />
        <label htmlFor="registered-on">登録日</label>
        <input
          id="registered-on"
          type="date"
          className="in"
          value={value.invoice_registered_on ?? ''}
          onChange={(e) => set({ invoice_registered_on: e.target.value || null })}
        />
        <span className="sub sm">適格請求書発行事業者だけ</span>
      </span>
    </>
  )
}
