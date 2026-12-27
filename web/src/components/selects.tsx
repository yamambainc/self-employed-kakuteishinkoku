import type { Schemas } from '../api/client'
import { useAccounts, usePartners, useTaxCategories } from '../api/hooks'

const CATEGORIES = [
  ['EXPENSE', '費用'],
  ['REVENUE', '収益'],
  ['ASSET', '資産'],
  ['LIABILITY', '負債'],
  ['EQUITY', '資本'],
] as const

interface Props {
  value: string
  onChange: (value: string) => void
  label: string
  empty?: string
  disabled?: boolean
  invalid?: boolean
}

export function AccountSelect({
  value,
  onChange,
  label,
  empty = '科目を選ぶ',
  disabled = false,
  invalid = false,
  categories,
}: Props & { categories?: string[] }) {
  const { data = [] } = useAccounts()
  const groups = CATEGORIES.filter(([c]) => !categories || categories.includes(c))
  const shown = data.filter(
    (a) => (a.is_active || a.code === value) && (!categories || categories.includes(a.category)),
  )
  // 種類を絞った一覧は短いので、分けない
  const common = categories
    ? []
    : CATEGORIES.flatMap(([c]) => shown.filter((a) => a.is_common && a.category === c))
  const option = (a: Schemas['Account']) => (
    <option key={a.code} value={a.code}>
      {a.example ? `${a.name}：${a.example}` : a.name}
    </option>
  )
  return (
    <select
      className="in"
      aria-label={label}
      aria-invalid={invalid}
      disabled={disabled}
      value={value}
      onChange={(e) => onChange(e.target.value)}
    >
      <option value="">{empty}</option>
      {common.length > 0 && <optgroup label="よく使う科目">{common.map(option)}</optgroup>}
      {groups.map(([category, name]) => (
        <optgroup key={category} label={name}>
          {shown.filter((a) => a.category === category && !common.includes(a)).map(option)}
        </optgroup>
      ))}
    </select>
  )
}

export function PartnerSelect({
  value,
  onChange,
  label,
  empty = '取引先なし',
  invalid = false,
}: Props) {
  const { data = [] } = usePartners()
  return (
    <select
      className="in"
      aria-label={label}
      aria-invalid={invalid}
      value={value}
      onChange={(e) => onChange(e.target.value)}
    >
      <option value="">{empty}</option>
      {data
        .filter((p) => p.is_active || p.id === value)
        .map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
    </select>
  )
}

const SIDES: Record<string, string[]> = {
  EXPENSE: ['PURCHASE', 'PURCHASE_RETURN', 'BAD_DEBT'],
  REVENUE: ['SALE', 'SALE_RETURN', 'BAD_DEBT_RECOVERY'],
}

/** 科目の分類に合う税区分だけを出す。資産や事業主借では、すべてを出す。 */
export function TaxCategorySelect({
  value,
  onChange,
  label,
  empty = '税区分: 科目の既定',
  category,
}: Props & { category?: string | undefined }) {
  const { data = [] } = useTaxCategories()
  const sides = category ? SIDES[category] : undefined
  return (
    <select
      className="in"
      aria-label={label}
      value={value}
      onChange={(e) => onChange(e.target.value)}
    >
      <option value="">{empty}</option>
      {data
        .filter((t) => !sides || sides.includes(t.side) || t.code === value)
        .map((t) => (
          <option key={t.code} value={t.code}>
            {t.name}
          </option>
        ))}
    </select>
  )
}
