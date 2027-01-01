import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'

import { api, unwrap, type ApiError } from '../api/client'
import {
  useAccounts,
  useApplicableRule,
  useOpenLiabilities,
  usePartners,
  useTaxCategories,
  useYears,
} from '../api/hooks'
import { parseYen, percent, yen } from '../format'
import { CreditSelect, usesCredit } from './CreditSelect'
import { DocumentPicker } from './DocumentPicker'
import {
  apportion,
  CATEGORIES,
  fitsSide,
  lineError,
  splitLine,
  totals,
  withAccount,
  withPartner,
  type Draft,
  type DraftLine,
} from './entry'
import { onlyPartner } from './EntryCandidates'
import { AddPartner } from './PartnerDialog'
import { AccountSelect, PartnerSelect, TaxCategorySelect } from './selects'
import { ErrorNote } from './ui'

const SIDES = [
  ['DEBIT', '借方'],
  ['CREDIT', '貸方'],
] as const

interface Props {
  draft: Draft
  onChange: (draft: Draft) => void
  error?: ApiError | null
  /** 取引から作る仕訳では、日付を明細に合わせる。 */
  fixedDate?: boolean
  /** API の誤りの位置の前に付く部分。 */
  prefix?: string
  /** 明細の相手の名前。取引先を追加するときの、初めの値にする。 */
  counterparty?: string | undefined
}

export function EntryEditor({
  draft,
  onChange,
  error,
  fixedDate = false,
  prefix = '',
  counterparty = '',
}: Props) {
  const [picking, setPicking] = useState(false)
  const { difference } = totals(draft.lines)
  const split = useMutation({
    mutationFn: (input: { line: DraftLine; day: string; rule_id: string; amount: number }) =>
      unwrap(
        api.GET('/api/books/v1/apportionment-rules/{rule_id}/split', {
          params: { path: { rule_id: input.rule_id }, query: { amount: input.amount } },
        }),
      ),
    onSuccess: (x, { line, day }) => {
      // 計算の間に、割合の決まる項目を変えた行は、分けない
      const now = draft.lines.find((l) => l.key === line.key)
      if (draft.date !== day || now?.account !== line.account || now.partner !== line.partner)
        return
      onChange(apportion(draft, line.key, x))
    },
  })
  const setLine = (key: string, values: Partial<DraftLine>) =>
    onChange({
      ...draft,
      lines: draft.lines.map((l) => (l.key === key ? { ...l, ...values } : l)),
    })
  const at = (path: string) => error?.at(`${prefix}/${path}`)

  return (
    <div>
      {!fixedDate && (
        <div className="row" style={{ marginBottom: 12 }}>
          <label htmlFor="entry-date">取引日</label>
          <input
            id="entry-date"
            type="date"
            className="in"
            required
            value={draft.date}
            onChange={(e) => onChange({ ...draft, date: e.target.value })}
          />
          <span className="err">{at('entry_date')}</span>
        </div>
      )}
      {SIDES.map(([side, name]) => (
        <div key={side}>
          {draft.lines.map((line, index) =>
            line.side === side ? (
              <LineEditor
                key={line.key}
                line={line}
                name={name}
                counterparty={counterparty}
                isFirst={draft.lines.findIndex((l) => l.side === side) === index}
                canRemove={draft.lines.filter((l) => l.side === side).length > 1}
                error={lineError(index, at)}
                onChange={(values) => setLine(line.key, values)}
                onSplit={() => onChange(splitLine(draft, side))}
                day={draft.date}
                onApportion={(rule_id, amount) =>
                  split.mutate({ line, day: draft.date, rule_id, amount })
                }
                onRemove={() =>
                  onChange({ ...draft, lines: draft.lines.filter((l) => l.key !== line.key) })
                }
              />
            ) : null,
          )}
        </div>
      ))}
      <ErrorNote error={split.error} />
      <div className="entry-line">
        <label htmlFor="entry-description" style={{ paddingTop: 6 }}>
          摘要
        </label>
        <input
          id="entry-description"
          className="in"
          style={{ gridColumn: '2 / 5' }}
          maxLength={200}
          value={draft.description}
          onChange={(e) => onChange({ ...draft, description: e.target.value })}
        />
      </div>
      <div className="entry-line">
        <span className="lb">証憑</span>
        <div className="row" style={{ gridColumn: '2 / 5' }}>
          {draft.documents.map((d) => (
            <span key={d.id}>
              <a href={`/api/books/v1/documents/${d.id}/content`} target="_blank" rel="noreferrer">
                {d.file_name}
              </a>{' '}
              <button
                type="button"
                className="link sm"
                aria-label={`${d.file_name} を外す`}
                onClick={() =>
                  onChange({ ...draft, documents: draft.documents.filter((x) => x.id !== d.id) })
                }
              >
                外す
              </button>
            </span>
          ))}
          <button type="button" className="btn s" onClick={() => setPicking(true)}>
            証憑を追加
          </button>
        </div>
      </div>
      <details className="sub sm">
        <summary>借方と貸方の選び方</summary>
        借方は、増えた資産と経費。貸方は、減った資産（お金の出どころ）と売上。経費を払ったときは、借方に経費、貸方に払った口座。売上が入ったときは、借方に入った口座、貸方に売上高。
      </details>
      <p className={difference === 0 ? 'sub sm' : 'err'} aria-live="polite">
        借方 {yen(totals(draft.lines).debit)}　貸方 {yen(totals(draft.lines).credit)}　差額{' '}
        {yen(Math.abs(difference))}
      </p>
      {picking && (
        <DocumentPicker
          date={draft.date}
          amount={Math.max(0, ...draft.lines.map((l) => parseYen(l.amount) ?? 0))}
          partner={onlyPartner(draft.lines.map((l) => l.partner))}
          chosen={draft.documents.map((d) => d.id)}
          onClose={() => setPicking(false)}
          onPick={(document) => {
            setPicking(false)
            onChange({ ...draft, documents: [...draft.documents, document] })
          }}
        />
      )}
    </div>
  )
}

function LineEditor({
  line,
  name,
  counterparty,
  isFirst,
  canRemove,
  error,
  onChange,
  onSplit,
  onRemove,
  day,
  onApportion,
}: {
  line: DraftLine
  name: string
  counterparty: string
  isFirst: boolean
  canRemove: boolean
  error: string | undefined
  onChange: (values: Partial<DraftLine>) => void
  onSplit: () => void
  onRemove: () => void
  day: string
  /** 按分の割合で、家事の分を事業主貸の行に分ける。 */
  onApportion: (ruleId: string, amount: number) => void
}) {
  const [details, setDetails] = useState(line.taxDate !== '' || line.taxAmount !== '')
  const { data: accounts = [] } = useAccounts()
  const { data: categories = [] } = useTaxCategories()
  const { data: partners = [] } = usePartners()
  const account = accounts.find((a) => a.code === line.account)
  // 償却や売却で資産を減らす行には、既定の税区分を使わない
  const reducesAsset = account?.category === 'ASSET' && line.side === 'CREDIT'
  const defaultTax = reducesAsset ? null : account?.default_tax_category
  const tax = categories.find((t) => t.code === (line.tax || defaultTax))
  const isSale = tax?.treatment === 'TAXABLE' && ['SALE', 'SALE_RETURN'].includes(tax.side)
  const { data: years } = useYears()
  const settings = years?.items.find((y) => String(y.year) === day.slice(0, 4))?.settings
  const method = settings?.consumption_tax_method
  const isPurchase = tax?.treatment === 'TAXABLE' && tax.side.startsWith('PURCHASE')

  const isPayment = account?.category === 'LIABILITY' && line.side === 'DEBIT'
  const { data: liabilities = [] } = useOpenLiabilities(isPayment)
  const payables = liabilities.filter((x) => x.account_code === line.account)
  const payable = isPayment && (payables.length > 0 || line.settles !== '')

  // 支払いのときに按分する科目。まだ分けていない額だけを対象にする
  const isExpense = line.side === 'DEBIT' && account?.category === 'EXPENSE' && day !== ''
  const { data: rule } = useApplicableRule(
    { account_code: line.account, date: day, ...(line.partner && { partner_id: line.partner }) },
    isExpense,
  )
  const amount = parseYen(line.amount) ?? 0

  const mustChoose =
    (account?.category === 'EXPENSE' || account?.category === 'REVENUE') &&
    !account.default_tax_category
  const emptyTax = mustChoose
    ? '税区分を選んでください'
    : tax && !line.tax
      ? `${tax.name}（既定）`
      : '税区分なし'

  if (line.fixed) {
    return (
      <div className="entry-line">
        <span className="lb">{isFirst ? name : ''}</span>
        <AccountSelect
          label={`${name}の科目`}
          value={line.account}
          disabled
          onChange={() => undefined}
        />
        <input className="in num" aria-label={`${name}の金額`} disabled value={amountText(line)} />
        <span className="sub sm" style={{ paddingTop: 5 }}>
          明細の金額で固定
        </span>
      </div>
    )
  }
  return (
    <div className="entry-line">
      <span className="lb">{isFirst ? name : ''}</span>
      <AccountSelect
        label={`${name}の科目`}
        value={line.account}
        invalid={error !== undefined}
        onChange={(value) => onChange(withAccount(value))}
      />
      <input
        className="in num"
        inputMode="numeric"
        aria-label={`${name}の金額`}
        value={line.amount}
        onChange={(e) => onChange({ amount: e.target.value, taxAmount: '' })}
        onBlur={() => onChange({ amount: amountText(line) })}
      />
      <span className="row">
        {isFirst ? (
          <button type="button" className="btn s" onClick={onSplit}>
            行を分ける
          </button>
        ) : null}
        {canRemove && (
          <button type="button" className="link sm" onClick={onRemove}>
            行を消す
          </button>
        )}
      </span>
      <div className="entry-extra">
        <TaxCategorySelect
          label={`${name}の税区分`}
          value={line.tax}
          category={account?.category}
          empty={emptyTax}
          onChange={(value) => onChange({ tax: value, invoice: '', taxAmount: '', category: '' })}
        />
        <PartnerSelect
          label={`${name}の取引先`}
          value={line.partner}
          onChange={(value) =>
            onChange(
              withPartner(
                line,
                value,
                partners.find((p) => p.id === value),
                accounts,
              ),
            )
          }
        />
        <AddPartner
          name={counterparty}
          account={account && fitsSide(account, line.side) ? account.code : ''}
          onSaved={(saved) => onChange(withPartner(line, saved.id, saved, accounts))}
        />
        {isPurchase && (
          <CreditSelect
            label={`${name}の控除の根拠`}
            empty="控除の根拠: 自動"
            value={line.invoice}
            isUsed={usesCredit(settings)}
            onChange={(value) => onChange({ invoice: value as DraftLine['invoice'] })}
          />
        )}
        {isSale && (method === 'SIMPLIFIED' || line.category !== '') && (
          <select
            className="in"
            aria-label={`${name}の事業区分`}
            value={line.category}
            onChange={(e) => onChange({ category: e.target.value })}
          >
            <option value="">事業区分: 年分の設定</option>
            {CATEGORIES.map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
          </select>
        )}
        {isExpense && rule && amount > 0 && (
          <button type="button" className="btn s" onClick={() => onApportion(rule.id, amount)}>
            家事の分を分ける（事業 {percent(rule)}）
          </button>
        )}
        {payable && (
          <select
            className="in"
            aria-label="支払う計上"
            value={line.settles}
            onChange={(e) => onChange({ settles: e.target.value })}
          >
            <option value="">支払う計上を選ぶ</option>
            {payables.map((x) => (
              <option key={x.line_id} value={x.line_id}>
                仕訳 {x.entry_no}　{x.entry_date}　残り {yen(x.remaining_amount)}　{x.description}
              </option>
            ))}
            {line.settles && !payables.some((x) => x.line_id === line.settles) && (
              <option value={line.settles}>今の計上</option>
            )}
          </select>
        )}
        {tax && !details && (
          <button type="button" className="link sm" onClick={() => setDetails(true)}>
            税率を決める日、税額
          </button>
        )}
        {tax && details && (
          <>
            <label className="row">
              引き渡しの日
              <input
                type="date"
                className="in"
                value={line.taxDate}
                onChange={(e) => onChange({ taxDate: e.target.value, taxAmount: '' })}
              />
            </label>
            {tax.treatment === 'TAXABLE' && (
              <label className="row">
                消費税額
                <input
                  className="in num"
                  style={{ width: 100 }}
                  inputMode="numeric"
                  placeholder="自動"
                  value={line.taxAmount}
                  onChange={(e) => onChange({ taxAmount: e.target.value })}
                />
              </label>
            )}
          </>
        )}
        {mustChoose && !line.tax && account.tax_note && (
          <span className="sub sm wide">{account.tax_note}</span>
        )}
        {error && (
          <span className="err" role="alert">
            {error}
          </span>
        )}
      </div>
    </div>
  )
}

function amountText(line: DraftLine): string {
  const amount = parseYen(line.amount)
  return amount === null ? line.amount : yen(amount)
}
