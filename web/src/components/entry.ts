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

/** 科目を選び直した行。税区分などは、前の科目のものを残さない。 */
export const withAccount = (account: string): Partial<DraftLine> => ({
  account,
  tax: '',
  invoice: '',
  taxAmount: '',
  category: '',
  settles: '',
})

/** 借方の収益と、貸方の経費は、返品や値引きになるので、自動では入れない。 */
export const fitsSide = (account: Schemas['Account'], side: Side): boolean =>
  account.category !== (side === 'DEBIT' ? 'REVENUE' : 'EXPENSE')

/** 取引先を選んだときに、空の科目に入れる科目。無ければ空。 */
export function defaultAccount(
  partner: Schemas['Partner'] | undefined,
  accounts: Schemas['Account'][],
  side: Side,
): string {
  const found = accounts.find((a) => a.code === partner?.default_account_code)
  return partner?.is_active && found?.is_active && fitsSide(found, side) ? found.code : ''
}

/** 取引先を選んだ行。科目が空なら、取引先の既定の科目を入れる。 */
export function withPartner(
  line: DraftLine,
  id: string,
  partner: Schemas['Partner'] | undefined,
  accounts: Schemas['Account'][],
): Partial<DraftLine> {
  const account = line.account ? '' : defaultAccount(partner, accounts, line.side)
  return { partner: id, ...(account && withAccount(account)) }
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

/** 1 つの行を、事業の分と、事業主貸にする家事の分に分ける。計算の間に額が変わった行は、分けない。 */
export function apportion(draft: Draft, key: string, x: Schemas['ApportionedAmount']): Draft {
  const { business_amount: business, private_amount: own } = x
  const index = draft.lines.findIndex((l) => l.key === key)
  const line = draft.lines[index]
  if (!line || own === 0 || parseYen(line.amount) !== business + own) return draft
  const lines = [...draft.lines]
  const rest = newLine(line.side, { account: x.private_account_code, amount: yen(own) })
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

/** 固定資産の科目に変えた内容を、下書きに入れる。 */
export const toAssetDraft = (draft: Draft, lines: Schemas['AssetEntryLine'][]): Draft => ({
  ...draft,
  lines: draft.lines.map((l, i) => {
    const made = lines[i]
    return made ? { ...l, account: made.account_code, tax: made.tax_category_code ?? '' } : l
  }),
})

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

/** 合計か、どれかの行の税込の額と同じか。 */
export const hasAmount = (entry: Schemas['JournalEntry'], amount: number) =>
  entry.amount === amount ||
  entry.lines.some((l) => l.tax_parent_line_no === null && l.gross_amount === amount)
