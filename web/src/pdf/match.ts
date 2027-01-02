import { addDays } from '../format'
import type { Found } from './receipt'

/** 照らすのに要る、仕訳の項目。 */
interface Entry {
  id: string
  year: number
  entry_date: string
  amount: number
  documents: unknown[]
}

export interface Match<E> {
  /** 仕訳の額と一致した、PDF の金額 */
  amount: number
  /** その額の仕訳。2 件以上あれば、どれかを決めない */
  entry: E | null
}

/** 支払いが、書類の日付からずれる日数。証憑から未仕訳の取引を探すときと同じ幅 */
export const DAYS_BEFORE = 7
export const DAYS_AFTER = 14

/**
 * PDF の金額の候補のうち、仕訳の額と完全に一致するものが 1 つだけなら返す。
 *
 * 偶然の一致を避けるため、PDF の取引日の候補に近い、証憑の無い仕訳だけと照らす。
 *
 * partial は、同じ額の仕訳が多く、全部は読めなかった金額。
 */
export function matchEntries<E extends Entry>(
  found: Found,
  entries: E[],
  closedYears: ReadonlySet<number>,
  partial: ReadonlySet<number> = new Set(),
): Match<E> | null {
  const isNear = (e: E) =>
    found.days.values.some(
      (day) =>
        e.entry_date >= addDays(day, -DAYS_BEFORE) && e.entry_date <= addDays(day, DAYS_AFTER),
    )
  const open = [...new Map(entries.map((e) => [e.id, e])).values()].filter(
    (e) => e.documents.length === 0 && !closedYears.has(e.year) && isNear(e),
  )
  const amounts = found.amounts.values.filter((a) => open.some((e) => e.amount === a))
  const [amount] = amounts
  if (amount === undefined || amounts.length > 1) return null
  // 読めなかった仕訳が、ほかの金額と一致するかもしれない
  if (found.amounts.values.some((a) => a !== amount && partial.has(a))) return null
  const same = open.filter((e) => e.amount === amount)
  return { amount, entry: same.length === 1 && !partial.has(amount) ? (same[0] ?? null) : null }
}
