import type { Schemas } from '../api/client'
import { parseYen, yen } from '../format'

type Side = 'DEBIT' | 'CREDIT'
type InvoiceStatus = 'QUALIFIED' | 'LEDGER_ONLY' | 'TRANSITIONAL' | 'NONE'

/** 簡易課税の事業区分。 */
export const CATEGORIES = [
  ['TYPE_1', '第 1 種（卸売業）'],
  ['TYPE_2', '第 2 種（小売業など）'],
  ['TYPE_3', '第 3 種（製造業、建設業など）'],
  ['TYPE_4', '第 4 種（飲食店業など）'],
  ['TYPE_5', '第 5 種（サービス業など）'],
  ['TYPE_6', '第 6 種（不動産業）'],
] as const

/** 行のそばに出す誤り。 */
const LINE_FIELDS = [
  'account_code',
  'tax_category_code',
  'invoice_status',
  'tax_date',
  'tax_amount',
  'simplified_category',
  'partner_id',
  'settles_line_id',
]
export const INLINE_ERRORS = new RegExp(`/lines/\\d+/(${LINE_FIELDS.join('|')})$`)

export function lineError(
  index: number,
  at: (path: string) => string | undefined,
): string | undefined {
  const found = LINE_FIELDS.map((f) => at(`lines/${index}/${f}`)).filter(Boolean)
  return found.length > 0 ? [...new Set(found)].join('、') : undefined
}

/** 入力の途中の仕訳行。 */
export interface DraftLine {
  key: string
  side: Side
  account: string
  amount: string
  partner: string
  tax: string
  invoice: InvoiceStatus | ''
  taxDate: string
  taxAmount: string
  /** 簡易課税の事業区分。空なら、年分の設定を使う。 */
  category: string
  memo: string
  /** 支払う負債を計上した仕訳行。 */
  settles: string
  /** 明細の金額で固定した、口座の行。 */
  fixed: boolean
}

export interface Draft {
  date: string
  description: string
  lines: DraftLine[]
  documents: { id: string; file_name: string }[]
}

export function newLine(side: Side, values: Partial<DraftLine> = {}): DraftLine {
  return {
    key: crypto.randomUUID(),
    side,
    account: '',
    amount: '',
    partner: '',
    tax: '',
    invoice: '',
    taxDate: '',
    taxAmount: '',
    category: '',
    memo: '',
    settles: '',
    fixed: false,
    ...values,
  }
}

export const debitFirst = (lines: DraftLine[]): DraftLine[] =>
  lines.toSorted((a, b) => Number(a.side === 'CREDIT') - Number(b.side === 'CREDIT'))

export function totals(lines: DraftLine[]): { debit: number; credit: number; difference: number } {
  const sum = (side: Side) =>
    lines.filter((l) => l.side === side).reduce((n, l) => n + (parseYen(l.amount) ?? 0), 0)
  const debit = sum('DEBIT')
  const credit = sum('CREDIT')
  return { debit, credit, difference: debit - credit }
}

export function isComplete(draft: Draft): boolean {
  return (
    draft.date !== '' &&
    draft.lines.length >= 2 &&
    draft.lines.every((l) => l.account !== '' && (parseYen(l.amount) ?? 0) > 0) &&
    totals(draft.lines).difference === 0
  )
}

/** 行を足し、残りの額を入れる。残りが無ければ空にする。 */
export function splitLine(draft: Draft, side: Side): Draft {
  const { difference } = totals(draft.lines)
  const rest = side === 'DEBIT' ? -difference : difference
  const line = newLine(side, { amount: rest > 0 ? yen(rest) : '' })
  const last = draft.lines.findLastIndex((l) => l.side === side)
  const lines = [...draft.lines]
  lines.splice(last < 0 ? lines.length : last + 1, 0, line)
  return { ...draft, lines }
}

/** 1 つの行を、事業の分と、事業主貸にする家事の分に分ける。 */
export function apportion(draft: Draft, key: string, business: number, ownerDraw: string): Draft {
  const index = draft.lines.findIndex((l) => l.key === key)
  const line = draft.lines[index]
  const total = parseYen(line?.amount ?? '') ?? 0
  if (!line || business >= total) return draft
  const lines = [...draft.lines]
  const rest = newLine(line.side, { account: ownerDraw, amount: yen(total - business) })
  const kept = business > 0 ? [{ ...line, amount: yen(business), taxAmount: '' }] : []
  lines.splice(index, 1, ...kept, rest)
  return { ...draft, lines }
}

export function toContent(draft: Draft): Schemas['EntryContent'] {
  return {
    entry_date: draft.date,
    description: draft.description,
    document_ids: draft.documents.map((d) => d.id),
    lines: draft.lines.map((l) => ({
      side: l.side,
      account_code: l.account,
      amount: parseYen(l.amount) ?? 0,
      partner_id: l.partner || null,
      tax_category_code: l.tax || null,
      invoice_status: l.invoice || null,
      tax_date: l.taxDate || null,
      tax_amount: parseYen(l.taxAmount),
      simplified_category: l.category || null,
      memo: l.memo || null,
      settles_line_id: l.settles || null,
    })),
  }
}

/** 税抜経理で分けた消費税の行を除く。登録するときに、本体の行の税込の額から作り直される。 */
export const grossLines = (entry: Schemas['JournalEntry']) =>
  entry.lines.filter((l) => l.tax_parent_line_no === null)

/** 最初から登録してある、固定資産の科目。 */
export const ASSET_ACCOUNT = 'tools'

/** 経費の行を固定資産の科目にする。家事の分も資産に入れ、消費税の対象から除く。 */
export function toAssetDraft(draft: Draft, expenses: string[], ownerDraw: string): Draft {
  return {
    ...draft,
    lines: draft.lines.map((l) => {
      if (l.side !== 'DEBIT' || l.fixed) return l
      if (expenses.includes(l.account)) return { ...l, account: ASSET_ACCOUNT }
      if (l.account === ownerDraw)
        return { ...l, account: ASSET_ACCOUNT, tax: 'purchase_out_of_scope' }
      return l
    }),
  }
}

/** 経費の行と事業主貸の行から分かる、事業の割合。万分率で返し、分けていなければ空にする。 */
export function businessShare(draft: Draft, expenses: string[], ownerDraw: string): number | null {
  const sum = (codes: string[]) =>
    draft.lines
      .filter((l) => l.side === 'DEBIT' && codes.includes(l.account))
      .reduce((n, l) => n + (parseYen(l.amount) ?? 0), 0)
  const [business, own] = [sum(expenses), sum([ownerDraw])]
  return own > 0 && business > 0 ? Math.round((business * 10_000) / (business + own)) : null
}

/** 登録済みの仕訳を、訂正のための入力にする。 */
export function fromEntry(entry: Schemas['JournalEntry'], fixedAccounts: string[]): Draft {
  return {
    date: entry.entry_date,
    description: entry.description,
    documents: entry.documents,
    lines: debitFirst(
      grossLines(entry).map((l) =>
        newLine(l.side, {
          account: l.account_code,
          amount: yen(l.gross_amount),
          partner: l.partner_id ?? '',
          tax: l.tax_category_code ?? '',
          invoice: l.invoice_status ?? '',
          taxDate: l.tax_date && l.tax_date !== entry.entry_date ? l.tax_date : '',
          taxAmount: l.tax_amount === null ? '' : yen(l.tax_amount),
          category: l.simplified_category ?? '',
          memo: l.memo ?? '',
          settles: l.settles_line_id ?? '',
          fixed: fixedAccounts.includes(l.account_code),
        }),
      ),
    ),
  }
}
