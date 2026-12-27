import { useState, type ReactNode } from 'react'

import type { Schemas } from '../api/client'
import { useTaxOptions } from '../api/hooks'
import { CATEGORIES } from '../components/entry'
import { parseYen, yen } from '../format'

export type Settings = Schemas['Settings']

/** 特例の名前。選べる年分は、税マスタで決まる。 */
export const SPECIALS: Record<string, string> = {
  TWENTY_PERCENT: '2 割特例',
  THIRTY_PERCENT: '3 割特例',
}

export const INITIAL: Settings = {
  return_type: 'BLUE',
  consumption_tax_method: 'EXEMPT',
  tax_accounting: 'INCLUDED',
  tax_accrued_in: 'THIS_YEAR',
  has_taxable_election: false,
  is_exemption_restricted: false,
}

const METHODS = [
  ['EXEMPT', '免税'],
  ['SIMPLIFIED', '簡易課税'],
  ['STANDARD', '本則課税'],
] as const

const METHOD_HELP = {
  EXEMPT: '消費税を納めない。インボイスの登録が無く、過去の売上も少ない人',
  SIMPLIFIED: '売上の消費税から、業種ごとの割合で納付額を求める。届出を出した人だけ',
  STANDARD: '売上の消費税から、仕入れや経費の消費税を引く。ほかに当てはまらない課税事業者',
}

/** 前の年分と同じ値の項目。空の項目と、毎年変わる項目は除く。 */
export const sameSettings = (before: Settings, now: Settings): (keyof Settings)[] =>
  (
    [
      'return_type',
      'consumption_tax_method',
      'consumption_tax_special_code',
      'simplified_category',
      'tax_accounting',
      'tax_accrued_in',
      'has_taxable_election',
      'invoice_registration_no',
    ] as const
  ).filter((x) => now[x] !== null && now[x] !== false && before[x] === now[x])

/** 年分の設定の入力欄。 */
export function SettingsFields({
  value,
  year,
  copied = [],
  onChange,
}: {
  value: Settings
  year: number
  /** 前の年分から写したままの項目。 */
  copied?: (keyof Settings)[]
  onChange: (value: Settings) => void
}) {
  const mark = (name: keyof Settings) =>
    copied.includes(name) && <span className="tag">前の年分から写した</span>
  const set = (values: Partial<Settings>) => onChange({ ...value, ...values })
  const exempt = value.consumption_tax_method === 'EXEMPT'
  const { data: options } = useTaxOptions(year)
  const special = options?.special_codes[0]
  const excluded = value.tax_accounting === 'EXCLUDED'
  // 入力のある欄は、たたまずに見せる
  const [isOpen] = useState(
    value.tax_accrued_in === 'NEXT_YEAR' ||
      value.interim_national_amount != null ||
      value.interim_local_amount != null ||
      value.has_taxable_election ||
      value.is_exemption_restricted,
  )
  return (
    <>
      <ReturnType value={value} onChange={set}>
        {mark('return_type')}
      </ReturnType>
      <Registration value={value} onChange={set}>
        {mark('invoice_registration_no')}
      </Registration>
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
                  ...(method === 'EXEMPT' && {
                    consumption_tax_special_code: null,
                    tax_accounting: 'INCLUDED',
                    tax_accrued_in: 'THIS_YEAR',
                    has_taxable_election: false,
                    is_exemption_restricted: false,
                  }),
                  ...(method !== 'SIMPLIFIED' && { simplified_category: null }),
                })
              }
            />
            {label}
          </label>
        ))}
        {mark('consumption_tax_method')}
      </span>
      <span />
      <span className="sub sm">{METHOD_HELP[value.consumption_tax_method]}</span>
      {!exempt && (
        <>
          <label htmlFor="taxable-from">課税事業者になった日</label>
          <span className="row">
            <input
              id="taxable-from"
              type="date"
              className="in"
              value={value.taxable_from ?? ''}
              onChange={(e) => set({ taxable_from: e.target.value || null })}
            />
            <span className="sub sm">
              この年の初めから課税事業者なら 1 月 1 日。年の途中で登録した年は、登録日
            </span>
          </span>
          {value.consumption_tax_method === 'SIMPLIFIED' && (
            <>
              <label htmlFor="simplified-category">事業区分</label>
              <span className="row">
                <select
                  id="simplified-category"
                  className="in"
                  value={value.simplified_category ?? ''}
                  onChange={(e) => set({ simplified_category: e.target.value || null })}
                >
                  <option value="">選んでください</option>
                  {CATEGORIES.map(([code, label]) => (
                    <option key={code} value={code}>
                      {label}
                    </option>
                  ))}
                </select>
                <span className="sub sm">仕訳の行で選んでいない売上に使います</span>
                {mark('simplified_category')}
              </span>
            </>
          )}
          {special && (
            <>
              <span className="lb">特例</span>
              <label className="plain">
                <input
                  type="checkbox"
                  checked={value.consumption_tax_special_code === special}
                  onChange={(e) =>
                    set({ consumption_tax_special_code: e.target.checked ? special : null })
                  }
                />
                {SPECIALS[special] ?? special}を使う（インボイスの登録で課税事業者になった年）
                {mark('consumption_tax_special_code')}
              </label>
            </>
          )}
          <span className="lb">経理方式</span>
          <span className="row" role="radiogroup" aria-label="経理方式">
            {(['INCLUDED', 'EXCLUDED'] as const).map((x) => (
              <label key={x} className="plain">
                <input
                  type="radio"
                  name="tax_accounting"
                  checked={value.tax_accounting === x}
                  onChange={() => set({ tax_accounting: x, tax_accrued_in: 'THIS_YEAR' })}
                />
                {x === 'INCLUDED' ? '税込' : '税抜'}
              </label>
            ))}
            <span className="sub sm">仕訳を登録した後に変えると、登録し直しが要ります</span>
            {mark('tax_accounting')}
          </span>
        </>
      )}
      <span className="lb">過去の課税売上高</span>
      <span className="row">
        <Yen
          label="2 年前の 1 年間"
          value={value.base_period_sales_amount}
          onChange={(x) => set({ base_period_sales_amount: x })}
        />
        <Yen
          label="前の年の 1〜6 月"
          value={value.specified_period_sales_amount}
          onChange={(x) => set({ specified_period_sales_amount: x })}
        />
        <Yen
          label="前の年の 1〜6 月に払った給与"
          value={value.specified_period_salary_amount}
          onChange={(x) => set({ specified_period_salary_amount: x })}
        />
      </span>
      <span />
      <span className="sub sm">
        免税でよいかの判定に使います。帳簿がこのツールにある年の売上高は、空なら帳簿から求めます
      </span>
      {!exempt && (
        <details className="fold" open={isOpen}>
          <summary>当てはまる人だけ：納付額の計上、中間納付、届出</summary>
          <div className="form">
            {!excluded && (
              <>
                <span className="lb">納付額の計上</span>
                <span className="row" role="radiogroup" aria-label="納付額の計上">
                  {(['THIS_YEAR', 'NEXT_YEAR'] as const).map((x) => (
                    <label key={x} className="plain">
                      <input
                        type="radio"
                        name="tax_accrued_in"
                        checked={value.tax_accrued_in === x}
                        onChange={() => set({ tax_accrued_in: x })}
                      />
                      {x === 'THIS_YEAR' ? 'この年の経費にする' : '納付した年の経費にする'}
                    </label>
                  ))}
                  {mark('tax_accrued_in')}
                </span>
              </>
            )}
            <span className="lb">中間納付</span>
            <span className="row">
              <Yen
                label="国税"
                value={value.interim_national_amount}
                onChange={(x) => set({ interim_national_amount: x })}
              />
              <Yen
                label="地方消費税"
                value={value.interim_local_amount}
                onChange={(x) => set({ interim_local_amount: x })}
              />
              <span className="sub sm">納付書の、納める額。無ければ空にします</span>
            </span>
            <span className="lb">届出など</span>
            <span>
              <label className="plain">
                <input
                  type="checkbox"
                  checked={value.has_taxable_election}
                  onChange={(e) => set({ has_taxable_election: e.target.checked })}
                />
                課税事業者選択届出書の効力がある
                {mark('has_taxable_election')}
              </label>
              <br />
              <label className="plain">
                <input
                  type="checkbox"
                  checked={value.is_exemption_restricted}
                  onChange={(e) => set({ is_exemption_restricted: e.target.checked })}
                />
                高額な資産を買ったことなどで、免税事業者になれない年
              </label>
            </span>
          </div>
        </details>
      )}
    </>
  )
}

interface FieldProps {
  value: Settings
  onChange: (values: Partial<Settings>) => void
  children?: ReactNode
}

export function ReturnType({ value, onChange, children }: FieldProps) {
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
              onChange={() => onChange({ return_type: type })}
            />
            {type === 'BLUE' ? '青色' : '白色'}
          </label>
        ))}
        {children}
      </span>
    </>
  )
}

/** インボイスの登録番号と登録日。 */
export function Registration({
  value,
  required = false,
  onChange,
  children,
}: FieldProps & { required?: boolean }) {
  return (
    <>
      <label htmlFor="registration-no">登録番号</label>
      <span className="row">
        <input
          id="registration-no"
          className="in"
          required={required}
          placeholder="T で始まる 14 文字"
          value={value.invoice_registration_no ?? ''}
          onChange={(e) => onChange({ invoice_registration_no: e.target.value.trim() || null })}
        />
        <label htmlFor="registered-on">登録日</label>
        <input
          id="registered-on"
          type="date"
          className="in"
          value={value.invoice_registered_on ?? ''}
          onChange={(e) => onChange({ invoice_registered_on: e.target.value || null })}
        />
        <span className="sub sm">
          {required
            ? '登録日は、この年の途中で登録したときに要ります'
            : 'インボイスの登録を受けた人だけ'}
        </span>
        {children}
      </span>
    </>
  )
}

export function Yen({
  label,
  name,
  value,
  onChange,
}: {
  label?: string
  /** 名前を欄の外に出すときの、読み上げの名前。 */
  name?: string
  value: number | null | undefined
  onChange: (value: number | null) => void
}) {
  return (
    <label className="row">
      {label}
      <input
        className="in num"
        style={{ width: 120 }}
        inputMode="numeric"
        aria-label={name}
        value={value == null ? '' : yen(value)}
        onChange={(e) => onChange(parseYen(e.target.value))}
      />
    </label>
  )
}
