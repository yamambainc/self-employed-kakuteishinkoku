import { useState } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router'

import { api, toApiError, unwrap, type Schemas } from '../api/client'
import {
  useCommand,
  useInvoice,
  useInvoices,
  useReceipts,
  useSettlementCandidates,
  useSuggestions,
  useTransaction,
  useWithholdings,
  useYears,
} from '../api/hooks'
import { DocumentPicker } from '../components/DocumentPicker'
import { AddPartner } from '../components/PartnerDialog'
import { ReasonDialog } from '../components/Reason'
import { AccountSelect, PartnerSelect, TaxCategorySelect } from '../components/selects'
import { ErrorNote, Loading, Tabs } from '../components/ui'
import { nextMonth, parseYen, readable, reportDay, yen } from '../format'
import { useYear } from '../year'
import { LedgerFiles } from './Reports'

type Invoice = Schemas['Invoice']
type Tab = 'open' | 'all' | 'withholding'
const TABS: [Tab, string][] = [
  ['open', '残高あり'],
  ['all', 'すべて'],
  ['withholding', '源泉徴収'],
]

export function InvoicesPage() {
  const { year } = useYear()
  const [params, setParams] = useSearchParams()
  const [partner, setPartner] = useState('')
  const [day, setDay] = useState(reportDay(year))
  // 新しい請求か、写す元の請求
  const [adding, setAdding] = useState<Invoice | 'new' | null>(null)
  // 消し込んだ後に移ってきたときの案内
  const message = (useLocation().state as { message?: string } | null)?.message
  const tab = TABS.find(([key]) => key === params.get('tab'))?.[0] ?? 'open'
  const id = params.get('id')
  const { data, error } = useInvoices({
    as_of: day,
    open_only: tab === 'open',
    ...(partner && { partner_id: partner }),
  })
  const select = (next: string | null) =>
    setParams({ tab, ...(next && { id: next }) }, { replace: true })

  const receipt = params.get('receipt')
  if (receipt) return <ReceiptInvoice id={receipt} />
  if (adding) {
    return (
      <>
        <h1>請求を登録</h1>
        <InvoiceForm
          {...(adding !== 'new' && { copied: adding })}
          onCancel={() => setAdding(null)}
          onDone={(made) => {
            setAdding(null)
            select(made.id)
          }}
        />
      </>
    )
  }
  return (
    <>
      <div className="row">
        <h1>売掛金</h1>
        <span className="grow" />
        <LedgerFiles name="receivable-ledger" />
        <button type="button" className="btn pri" onClick={() => setAdding('new')}>
          請求を登録
        </button>
      </div>
      {message && (
        <div className="note in2" role="status">
          {message}
        </div>
      )}
      <Tabs value={tab} items={TABS} onChange={(next) => setParams({ tab: next })} />
      {tab === 'withholding' ? (
        <WithholdingTab />
      ) : (
        <>
          <div className="row" style={{ marginBottom: 14 }}>
            <span className="lb">取引先</span>
            <PartnerSelect label="取引先" empty="すべて" value={partner} onChange={setPartner} />
            <label className="row">
              残高を見る日
              <input
                type="date"
                className="in"
                required
                value={day}
                onChange={(e) => e.target.value && setDay(e.target.value)}
              />
            </label>
          </div>
          <ErrorNote error={error} />
          {!data && !error && <Loading />}
          {data?.items.length === 0 && (
            <p className="sub">
              {tab === 'open' ? '残高のある請求はありません。' : '請求はありません。'}
            </p>
          )}
          {data && data.items.length > 0 && (
            <InvoiceTable data={data} selected={id} onSelect={select} />
          )}
          {data && !partner && data.total_balance !== data.ledger_balance && (
            <div className="note wa">
              請求の残高の合計が、帳簿の売掛金 {yen(data.ledger_balance)} 円と{' '}
              {yen(Math.abs(data.total_balance - data.ledger_balance))}{' '}
              円違います。請求を使わずに登録した売掛金の仕訳か、期首残高の売掛金の入力漏れ、期首から残る請求の登録漏れがあります。{' '}
              <Link
                to={`/books/reports?tab=ledger&account=accounts_receivable&from=${year.year}-01-01&to=${day}`}
              >
                売掛金の元帳を見る
              </Link>
            </div>
          )}
          {id && <InvoiceDetail key={id} id={id} onClose={() => select(null)} onCopy={setAdding} />}
          <Receipts />
        </>
      )}
    </>
  )
}

/** 入金の情報を写した請求の登録。登録した後に、消込へ進む。 */
function ReceiptInvoice({ id }: { id: string }) {
  const navigate = useNavigate()
  const transaction = useTransaction(id)
  const suggestions = useSuggestions(id)
  const candidates = useSettlementCandidates(id)
  const error = transaction.error ?? suggestions.error ?? candidates.error
  if (error) return <ErrorNote error={error} />
  if (!transaction.data || !suggestions.data || !candidates.data) return <Loading />
  const t = transaction.data
  const guess = suggestions.data.withholding
  return (
    <>
      <h1>請求を登録</h1>
      <div className="note in2">
        {t.line_date} の {readable(t.counterparty ?? t.description)} からの入金 {yen(t.amount)}{' '}
        円をもとにしています。
        {guess
          ? '請求の額と源泉徴収の額は、入金の額から計算した見込みです。請求書と比べてください。'
          : '請求書の額に直してください。'}
        登録すると、この入金の消込に進みます。
      </div>
      <InvoiceForm
        receipt={{
          partner: candidates.data.partner_id ?? '',
          name: t.counterparty,
          day: t.line_date,
          total: guess?.total_amount ?? t.amount,
          withholding: guess?.withholding_amount ?? 0,
        }}
        onCancel={() => void navigate(`/books/transactions?id=${id}`)}
        onDone={() => void navigate(`/books/settlements?transaction=${id}`)}
      />
    </>
  )
}

function InvoiceTable({
  data,
  selected,
  onSelect,
}: {
  data: Schemas['InvoiceList']
  selected: string | null
  onSelect: (id: string) => void
}) {
  return (
    <table>
      <thead>
        <tr>
          <th>発生日</th>
          <th>取引先</th>
          <th>番号</th>
          <th className="n">請求の額</th>
          <th className="n">源泉徴収の見込み</th>
          <th className="n">残高</th>
          <th>請求書</th>
        </tr>
      </thead>
      <tbody>
        {data.items.map((v) => (
          <tr
            key={v.id}
            className={`pick-row ${v.id === selected ? 'on' : ''}`}
            aria-current={v.id === selected}
            onClick={() => onSelect(v.id)}
          >
            <td>
              <button type="button" className="row-button" onClick={() => onSelect(v.id)}>
                {v.accrual_date}
              </button>
            </td>
            <td>{v.partner_name}</td>
            <td>
              {v.invoice_no} {v.is_opening && <span className="tag">期首から残る請求</span>}
              {v.has_withholding_difference && (
                <span className="tag wa">源泉徴収の額が見込みと違う</span>
              )}
            </td>
            <td className="n">{yen(v.total_amount)}</td>
            <td className="n">{v.withholding_amount > 0 && yen(v.withholding_amount)}</td>
            <td className="n b">{yen(v.balance_amount)}</td>
            <td>
              {v.documents.map((d) => (
                <Link key={d.id} to={`/books/documents?id=${d.id}`}>
                  {d.file_name}
                </Link>
              ))}
            </td>
          </tr>
        ))}
      </tbody>
      <tfoot>
        <tr>
          <td className="b" colSpan={5}>
            合計
          </td>
          <td className="n b">{yen(data.total_balance)}</td>
          <td />
        </tr>
      </tfoot>
    </table>
  )
}

/** 請求への入金と思われる、未仕訳の入金。 */
function Receipts() {
  const { data, error } = useReceipts()
  if (error) return <ErrorNote error={error} />
  if (!data || data.items.length === 0) return null
  return (
    <>
      <h2>請求に割り当てていない入金</h2>
      <table>
        <tbody>
          {data.items.map((t) => (
            <tr key={t.id}>
              <td style={{ width: 130 }}>{t.line_date}</td>
              <td>{readable(t.counterparty ?? t.description)}</td>
              <td className="n b">{yen(t.amount)}</td>
              <td className="n" style={{ width: 120 }}>
                <Link className="btn s pri" to={`/books/settlements?transaction=${t.id}`}>
                  消し込む
                </Link>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  )
}

function InvoiceDetail({
  id,
  onClose,
  onCopy,
}: {
  id: string
  onClose: () => void
  onCopy: (invoice: Invoice) => void
}) {
  const { data: v, error } = useInvoice(id)
  // 'edit'、'void' か、取り消す消込の ID
  const [mode, setMode] = useState<string | null>(null)
  if (!v) return error ? <ErrorNote error={error} /> : <Loading />
  if (mode === 'edit') {
    return (
      <section className="box" style={{ marginTop: 20 }} aria-label="請求の変更">
        <InvoiceForm invoice={v} onCancel={() => setMode(null)} onDone={() => setMode(null)} />
      </section>
    )
  }
  const settling = v.allocations.find((a) => a.settlement_id === mode)
  return (
    <section
      className="box"
      style={{ marginTop: 20 }}
      aria-label={`${v.partner_name}の請求 ${v.invoice_no ?? ''}`.trim()}
    >
      <div className="row">
        <b className="big">
          {v.partner_name}　{v.invoice_no}　{yen(v.total_amount)} 円
        </b>
        {v.voided_at && <span className="tag wa">取り消し済み</span>}
        <span className="grow" />
        <button type="button" className="link sm" onClick={onClose}>
          閉じる
        </button>
      </div>
      <dl className="kv" style={{ marginTop: 10 }}>
        <dt>発生日</dt>
        <dd>{v.accrual_date}</dd>
        <dt>今の残高</dt>
        <dd>{yen(v.balance_amount)} 円</dd>
        <dt>売上の仕訳</dt>
        <dd>
          {v.entry ? (
            <Link to={`/books/journal-entries?id=${v.entry.id}`}>仕訳 {v.entry.entry_no}</Link>
          ) : (
            '帳簿の開始日より前の請求なので、ありません'
          )}
        </dd>
      </dl>
      {v.allocations.length > 0 && (
        <table style={{ marginTop: 10 }}>
          <thead>
            <tr>
              <th>消込の日</th>
              <th className="n">入金から</th>
              <th className="n">源泉徴収</th>
              <th className="n">手数料</th>
              <th className="n">貸倒れ</th>
              <th className="n">仕訳</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {v.allocations.map((a) => (
              <tr key={a.settlement_id}>
                <td>{a.settled_on}</td>
                <td className="n">{yen(a.cash_amount)}</td>
                <td className="n">{yen(a.withholding_amount)}</td>
                <td className="n">{yen(a.fee_amount)}</td>
                <td className="n">{yen(a.bad_debt_amount)}</td>
                <td className="n">
                  <Link to={`/books/journal-entries?id=${a.entry.id}`}>{a.entry.entry_no}</Link>
                </td>
                <td className="n">
                  <button type="button" className="btn s" onClick={() => setMode(a.settlement_id)}>
                    消込を取り消す
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {!v.voided_at && (
        <div className="row end" style={{ marginTop: 14 }}>
          {v.balance_amount > 0 && (
            <Link className="btn" to={`/books/settlements?invoice=${v.id}`}>
              現金の受取や貸倒れを登録
            </Link>
          )}
          <button
            type="button"
            className="btn"
            disabled={v.allocations.length > 0}
            onClick={() => setMode('void')}
          >
            請求を取り消す
          </button>
          <button type="button" className="btn" onClick={() => setMode('edit')}>
            変更する
          </button>
          {!v.is_opening && (
            <button type="button" className="btn" onClick={() => onCopy(v)}>
              翌月の請求に写す
            </button>
          )}
        </div>
      )}
      {mode === 'void' && <VoidInvoiceDialog invoice={v} onClose={() => setMode(null)} />}
      {settling && (
        <VoidSettlementDialog id={settling.settlement_id} onClose={() => setMode(null)} />
      )}
    </section>
  )
}

function VoidInvoiceDialog({ invoice, onClose }: { invoice: Invoice; onClose: () => void }) {
  const run = useCommand((reason: string, key) =>
    unwrap(
      api.POST('/api/books/v1/invoices/{invoice_id}/void', {
        params: { path: { invoice_id: invoice.id }, header: key },
        body: { reason },
      }),
    ),
  )
  return (
    <ReasonDialog
      title="請求を取り消す"
      text="売上の仕訳を、反対仕訳で打ち消します。"
      pending={run.isPending}
      error={run.error}
      onClose={onClose}
      onSubmit={(reason) => run.mutate(reason, { onSuccess: onClose })}
    />
  )
}

function VoidSettlementDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const run = useCommand((reason: string, key) =>
    unwrap(
      api.POST('/api/books/v1/settlements/{settlement_id}/void', {
        params: { path: { settlement_id: id }, header: key },
        body: { reason },
      }),
    ),
  )
  return (
    <ReasonDialog
      title="消込を取り消す"
      text="消込の仕訳を、反対仕訳で打ち消します。同じ入金をまとめて消し込んだほかの請求も、残高が戻ります。もとの取引は、未仕訳に戻ります。"
      pending={run.isPending}
      error={run.error}
      onClose={onClose}
      onSubmit={(reason) => run.mutate(reason, { onSuccess: onClose })}
    />
  )
}

interface SalesDraft {
  key: string
  account: string
  tax: string
  amount: string
}
const salesLine = (values: Partial<SalesDraft> = {}): SalesDraft => ({
  key: crypto.randomUUID(),
  account: 'sales',
  tax: '',
  amount: '',
  ...values,
})

/** 請求の登録のもとにする入金。 */
interface Receipt {
  partner: string
  name: string | null
  day: string
  total: number
  withholding: number
}

function AmountInput({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  return (
    <input
      className="in num"
      style={{ width: 130 }}
      inputMode="numeric"
      aria-label="請求の額"
      required
      value={value}
      onChange={(e) => onChange(e.target.value)}
      onBlur={() => {
        const amount = parseYen(value)
        if (amount !== null && yen(amount) !== value) onChange(yen(amount))
      }}
    />
  )
}

function InvoiceForm({
  invoice,
  receipt,
  copied,
  onDone,
  onCancel,
}: {
  invoice?: Invoice
  receipt?: Receipt
  /** 写す元の請求。番号と摘要は写さない。 */
  copied?: Invoice
  onDone: (invoice: Invoice) => void
  onCancel: () => void
}) {
  const { data: years } = useYears()
  const source = invoice ?? copied
  const [partner, setPartner] = useState(source?.partner_id ?? receipt?.partner ?? '')
  const [no, setNo] = useState(invoice?.invoice_no ?? '')
  const [day, setDay] = useState(
    copied ? nextMonth(copied.accrual_date) : (invoice?.accrual_date ?? ''),
  )
  const withheld = source?.withholding_amount ?? receipt?.withholding
  const [withholding, setWithholding] = useState(withheld ? yen(withheld) : '')
  const [description, setDescription] = useState(invoice?.description ?? '')
  const initialTotal = invoice?.total_amount ?? receipt?.total
  const [lines, setLines] = useState<SalesDraft[]>(
    source && !source.is_opening
      ? source.sales_lines.map((x) =>
          salesLine({
            account: x.account_code,
            tax: x.tax_category_code ?? '',
            amount: yen(x.amount),
          }),
        )
      : [salesLine({ amount: initialTotal ? yen(initialTotal) : '' })],
  )
  /** 開始日より前の請求で、行の合計から直した額。直していなければ null。 */
  const [openingTotal, setOpeningTotal] = useState<string | null>(null)
  const [documents, setDocuments] = useState<{ id: string; file_name: string }[]>([])
  const [picking, setPicking] = useState(false)
  // 帳簿の開始日より前の請求では、どの年分を開いていても、売上を計上しない
  const isOpening = day !== '' && day < (years?.items[0]?.book_start_date ?? '')
  const isFixed = (invoice?.allocations.length ?? 0) > 0
  const linesTotal = lines.reduce((n, l) => n + (parseYen(l.amount) ?? 0), 0)
  const only = lines.length === 1 ? lines[0] : undefined
  const openingAmount = only?.amount ?? openingTotal ?? (linesTotal ? yen(linesTotal) : '')
  const total = isOpening ? (parseYen(openingAmount) ?? 0) : linesTotal

  const save = useCommand((_: null, key) => {
    const body = {
      partner_id: partner,
      invoice_no: no.trim() || null,
      accrual_date: day,
      total_amount: total,
      withholding_amount: parseYen(withholding) ?? 0,
      description,
      sales_lines: isOpening
        ? []
        : lines.map((l) => ({
            account_code: l.account,
            amount: parseYen(l.amount) ?? 0,
            tax_category_code: l.tax || null,
          })),
    }
    if (!invoice) {
      return unwrap(
        api.POST('/api/books/v1/invoices', {
          params: { header: key },
          body: { ...body, document_ids: documents.map((d) => d.id) },
        }),
      )
    }
    const { invoice_no, withholding_amount } = body
    return unwrap(
      api.PATCH('/api/books/v1/invoices/{invoice_id}', {
        params: { path: { invoice_id: invoice.id } },
        body: isFixed ? { invoice_no, withholding_amount } : body,
      }),
    )
  })
  const error = save.error ? toApiError(save.error) : null
  const changeLines = (next: SalesDraft[]) => {
    setLines(next)
    setOpeningTotal(null)
  }
  const set = (key: string, values: Partial<SalesDraft>) =>
    changeLines(lines.map((l) => (l.key === key ? { ...l, ...values } : l)))
  // 行が 2 つ以上なら、発生日を戻したときのために、元の行を残す
  const setOpeningAmount = (amount: string) =>
    only ? set(only.key, { amount }) : setOpeningTotal(amount)
  return (
    <form
      style={{ maxWidth: 860 }}
      onSubmit={(e) => {
        e.preventDefault()
        save.mutate(null, { onSuccess: onDone })
      }}
    >
      {isFixed && (
        <div className="note wa">
          消込のある請求では、番号と源泉徴収の見込みだけを変えられます。ほかを変えるときは、先に消込を取り消してください。
        </div>
      )}
      <fieldset className="plain">
        <div className="form">
          <span className="lb">取引先</span>
          <span className="row">
            <fieldset className="plain" disabled={isFixed}>
              <PartnerSelect
                label="取引先"
                empty="選んでください"
                value={partner}
                invalid={error?.at('/partner_id') !== undefined}
                onChange={setPartner}
              />
            </fieldset>
            {!isFixed && (
              <AddPartner
                name={readable(receipt?.name ?? null) ?? ''}
                onSaved={(saved) => setPartner(saved.id)}
              />
            )}
          </span>
          <label htmlFor="invoice-no">請求書の番号</label>
          <span>
            <input
              id="invoice-no"
              className="in"
              maxLength={60}
              value={no}
              onChange={(e) => setNo(e.target.value)}
            />
          </span>
          <label htmlFor="invoice-day">売上の発生日</label>
          <span>
            <input
              id="invoice-day"
              type="date"
              className="in"
              required
              disabled={isFixed}
              max={receipt?.day}
              value={day}
              onChange={(e) => setDay(e.target.value)}
            />
            <span className="sub sm" style={{ display: 'block' }}>
              請求書を出した日ではなく、品物を渡した日か、仕事を終えた日にします。
              {receipt && `入金の ${receipt.day} 以前の日です。`}
            </span>
          </span>
          <span className="lb">{isOpening ? '請求の額' : '売上'}</span>
          <fieldset className="plain" disabled={isFixed}>
            {isOpening && (
              <div className="note in2">
                帳簿の開始日より前の請求です。売上は計上せず、期首残高の売掛金の内訳として登録します。
              </div>
            )}
            {isOpening && <AmountInput value={openingAmount} onChange={setOpeningAmount} />}
            {!isOpening &&
              lines.map((l) => (
                <div key={l.key} className="row" style={{ marginBottom: 6 }}>
                  <AccountSelect
                    label="売上の科目"
                    categories={['REVENUE']}
                    value={l.account}
                    onChange={(account) => set(l.key, { account, tax: '' })}
                  />
                  <TaxCategorySelect
                    label="売上の税区分"
                    category="REVENUE"
                    empty="科目の既定の税区分"
                    value={l.tax}
                    onChange={(tax) => set(l.key, { tax })}
                  />
                  <AmountInput value={l.amount} onChange={(amount) => set(l.key, { amount })} />
                  {lines.length > 1 && (
                    <button
                      type="button"
                      className="link sm"
                      onClick={() => changeLines(lines.filter((x) => x.key !== l.key))}
                    >
                      行を消す
                    </button>
                  )}
                </div>
              ))}
            {!isOpening && (
              <span className="row">
                <button
                  type="button"
                  className="btn s"
                  onClick={() => changeLines([...lines, salesLine()])}
                >
                  行を足す
                </button>
                <span className="sub sm">税率ごとに行を分けます。合計 {yen(total)} 円</span>
              </span>
            )}
          </fieldset>
          <label htmlFor="invoice-withholding">源泉徴収の見込み</label>
          <span>
            <input
              id="invoice-withholding"
              className="in num"
              style={{ width: 130 }}
              inputMode="numeric"
              placeholder="0"
              value={withholding}
              onChange={(e) => setWithholding(e.target.value)}
            />
            <span className="sub sm" style={{ display: 'block' }}>
              原稿料やデザイン料など、支払う人が所得税を差し引く報酬だけに入力します。
            </span>
          </span>
          {!isOpening && (
            <>
              <label htmlFor="invoice-description">摘要</label>
              <input
                id="invoice-description"
                className="in"
                maxLength={200}
                disabled={isFixed}
                placeholder="空なら、取引先と請求書の番号にします"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            </>
          )}
          {!invoice && !isOpening && (
            <>
              <span className="lb">請求書のファイル</span>
              <span className="row">
                {documents.map((d) => (
                  <span key={d.id}>{d.file_name}</span>
                ))}
                <button type="button" className="btn s" onClick={() => setPicking(true)}>
                  証憑を追加
                </button>
              </span>
            </>
          )}
        </div>
      </fieldset>
      <ErrorNote error={save.error} />
      <div className="row end actions">
        <button type="button" className="btn" onClick={onCancel}>
          やめる
        </button>
        <button
          type="submit"
          className="btn pri"
          disabled={!partner || !day || total <= 0 || save.isPending}
        >
          {invoice ? '変更する' : '登録する'}
        </button>
      </div>
      {picking && (
        <DocumentPicker
          date={day}
          amount={total}
          partner={partner}
          chosen={documents.map((d) => d.id)}
          onClose={() => setPicking(false)}
          onPick={(document) => {
            setPicking(false)
            setDocuments([...documents, document])
          }}
        />
      )}
    </form>
  )
}

function WithholdingTab() {
  const { year } = useYear()
  const { data, error } = useWithholdings(year.year)
  return (
    <>
      <p className="sub">
        {year.year} 年に発生した報酬から源泉徴収される所得税です。申告書の「所得の内訳」になります。
      </p>
      <ErrorNote error={error} />
      {!data && !error && <Loading />}
      {data?.items.length === 0 && <p className="sub">源泉徴収された報酬はありません。</p>}
      {data && data.items.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>支払者</th>
              <th className="n">収入の額</th>
              <th className="n">源泉徴収税額</th>
              <th className="n">うち、まだ入金していない分</th>
            </tr>
          </thead>
          <tbody>
            {data.items.map((x) => (
              <tr key={x.partner_id}>
                <td>{x.partner_name}</td>
                <td className="n">{yen(x.revenue_amount)}</td>
                <td className="n">{yen(x.withheld_amount)}</td>
                <td className="n">{yen(x.unreceived_amount)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <td className="b" colSpan={2}>
                合計
              </td>
              <td className="n b">{yen(data.withheld_total)}</td>
              <td className="n b">{yen(data.unreceived_total)}</td>
            </tr>
          </tfoot>
        </table>
      )}
      <p className="sub sm">支払調書の額と違うときは、請求の見込みの額か、消込を直してください。</p>
    </>
  )
}
