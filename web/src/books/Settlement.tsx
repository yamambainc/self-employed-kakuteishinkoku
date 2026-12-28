import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'

import { api, toApiError, unwrap, type Schemas } from '../api/client'
import {
  useCommand,
  useInvoice,
  useInvoices,
  useSettlementCandidates,
  useSettlementPreview,
  useTransaction,
} from '../api/hooks'
import { AccountSelect, PartnerSelect } from '../components/selects'
import { ErrorNote, Loading } from '../components/ui'
import { dayInYear, parseYen, readable, yen } from '../format'
import { useYear } from '../year'

type Invoice = Schemas['Invoice']
const PARTS = ['cash_amount', 'withholding_amount', 'fee_amount', 'bad_debt_amount'] as const
type Part = (typeof PARTS)[number]
type Row = Record<Part, string>
const LABELS: Record<Part, string> = {
  cash_amount: '入金から',
  withholding_amount: '源泉徴収',
  fee_amount: '手数料',
  bad_debt_amount: '貸倒れ',
}
const LOSS_TAXES = [
  ['bad_debt_taxable_standard', '課税売上だった（標準税率）'],
  ['bad_debt_taxable_reduced_food', '課税売上だった（軽減税率、飲食料品）'],
  ['bad_debt_taxable_reduced_news', '課税売上だった（軽減税率、新聞）'],
  ['purchase_out_of_scope', '課税売上でなかった、または免税の年の売上'],
] as const
const EMPTY: Row = { cash_amount: '', withholding_amount: '', fee_amount: '', bad_debt_amount: '' }

/** 入金の取引の消込と、取引の無い現金の受取や貸倒れ。 */
export function SettlementPage() {
  const [params] = useSearchParams()
  const transaction = params.get('transaction')
  const invoice = params.get('invoice')
  return (
    <>
      <h1>売掛金の消込</h1>
      {transaction && <FromTransaction key={transaction} id={transaction} />}
      {!transaction && invoice && <FromInvoice key={invoice} id={invoice} />}
      {!transaction && !invoice && (
        <p className="sub">
          <Link to="/books/invoices">売掛金の画面</Link>で、入金か請求を選んでください。
        </p>
      )}
    </>
  )
}

function FromTransaction({ id }: { id: string }) {
  const transaction = useTransaction(id)
  const candidates = useSettlementCandidates(id)
  const error = transaction.error ?? candidates.error
  if (error) return <ErrorNote error={error} />
  if (!transaction.data || !candidates.data) return <Loading />
  if (transaction.data.entry) {
    return (
      <p>
        この取引は仕訳済みです。{' '}
        <Link to={`/books/journal-entries?id=${transaction.data.entry.id}`}>仕訳を見る</Link>
      </p>
    )
  }
  const first = candidates.data.candidates[0]
  return (
    <Allocate
      transaction={transaction.data}
      partner={first?.partner_id ?? candidates.data.partner_id ?? ''}
      day={transaction.data.line_date}
      rows={Object.fromEntries(
        (first?.allocations ?? []).map((a) => [
          a.invoice_id,
          {
            cash_amount: yen(a.cash_amount),
            withholding_amount: yen(a.withholding_amount),
            fee_amount: yen(a.fee_amount),
            bad_debt_amount: '',
          },
        ]),
      )}
    />
  )
}

function FromInvoice({ id }: { id: string }) {
  const { year } = useYear()
  const { data, error } = useInvoice(id)
  if (error) return <ErrorNote error={error} />
  if (!data) return <Loading />
  return (
    <Allocate partner={data.partner_id} day={dayInYear(year.year)} rows={{ [data.id]: EMPTY }} />
  )
}

function Allocate({
  transaction,
  partner: firstPartner,
  day: firstDay,
  rows: firstRows,
}: {
  transaction?: Schemas['Transaction']
  partner: string
  day: string
  rows: Record<string, Row>
}) {
  const navigate = useNavigate()
  const [partner, setPartner] = useState(firstPartner)
  const [day, setDay] = useState(firstDay)
  const [account, setAccount] = useState('cash')
  const [rows, setRows] = useState(firstRows)
  const [extra, setExtra] = useState('')
  // 課税事業者は、値引きにすると、書類が無くても元の売上の税率で差し引ける
  const { year } = useYear()
  const [feeAs, setFeeAs] = useState<'fees' | 'discount'>(
    year.settings.consumption_tax_method === 'EXEMPT' ? 'fees' : 'discount',
  )
  const [feeStatus, setFeeStatus] = useState<Schemas['SettlementInput']['fee_invoice_status']>(null)
  const [lossTax, setLossTax] = useState('')
  const [acknowledged, setAcknowledged] = useState<string[]>([])
  const { data, error } = useInvoices(
    { as_of: day, open_only: true, ...(partner && { partner_id: partner }) },
    partner !== '',
  )
  const invoices = data?.items ?? []
  const amount = (id: string, part: Part) => parseYen(rows[id]?.[part] ?? '') ?? 0
  const used = invoices.filter((v) => rows[v.id])
  const reduced = (id: string) => PARTS.reduce((n, p) => n + amount(id, p), 0)
  const allocated = used.reduce((n, v) => n + amount(v.id, 'cash_amount'), 0)
  const rest = transaction ? transaction.amount - allocated : 0
  // 入金の方が多ければ、残りの相手科目を選ぶ
  const extraLines = rest > 0 && extra ? [{ account_code: extra, amount: rest }] : []
  const needsLossTax = used.some((v) => v.is_opening && amount(v.id, 'bad_debt_amount') > 0)
  const isOver = used.some((v) => reduced(v.id) > v.balance_amount)
  const ready =
    used.length > 0 &&
    used.every((v) => reduced(v.id) > 0) &&
    !isOver &&
    (rest === 0 || extraLines.length > 0) &&
    (!needsLossTax || lossTax !== '')

  const body: Schemas['SettlementInput'] = {
    ...(transaction
      ? { transaction_id: transaction.id }
      : allocated > 0
        ? { cash_account_code: account }
        : {}),
    settled_on: day,
    allocations: used.map((v) => ({
      invoice_id: v.id,
      cash_amount: amount(v.id, 'cash_amount'),
      withholding_amount: amount(v.id, 'withholding_amount'),
      fee_amount: amount(v.id, 'fee_amount'),
      bad_debt_amount: amount(v.id, 'bad_debt_amount'),
    })),
    extra_lines: extraLines,
    fee_is_discount: feeAs === 'discount',
    fee_invoice_status: feeAs === 'fees' ? (feeStatus ?? null) : null,
    bad_debt_tax_category_code: needsLossTax ? lossTax : null,
    acknowledged_entry_ids: acknowledged,
  }
  const preview = useSettlementPreview(body, ready)
  const save = useCommand(
    (input: Schemas['SettlementInput'], key) =>
      unwrap(api.POST('/api/books/v1/settlements', { params: { header: key }, body: input })),
    // 一覧を読み直すと、この取引は仕訳済みになり、画面が替わる
    () =>
      void navigate('/books/invoices', {
        state: { message: '消し込みました。売上の入金として、仕訳を登録しました。' },
      }),
  )
  const problem = preview.error ? toApiError(preview.error) : null
  const duplicates =
    problem?.body.code === 'possible_duplicate' ? (problem.body.entry_ids as string[]) : []

  // 入金の残りを、選んだ請求に割り当てる
  const allocate = useMutation({
    mutationFn: (invoice_id: string) =>
      unwrap(
        api.GET('/api/books/v1/invoices/{invoice_id}/suggested-allocation', {
          params: {
            path: { invoice_id },
            query: { as_of: day, received_amount: Math.max(0, rest) },
          },
        }),
      ),
    onSuccess: (x, id) =>
      setRows((now) => ({
        ...now,
        [id]: {
          ...EMPTY,
          cash_amount: yen(x.cash_amount),
          withholding_amount: x.withholding_amount ? yen(x.withholding_amount) : '',
        },
      })),
  })
  const toggle = (v: Invoice, on: boolean) => {
    // 初めの額は入金の残りで決まるので、求める間は、ほかの割り当てを変えない
    if (allocate.isPending) return
    const next = Object.fromEntries(Object.entries(rows).filter(([id]) => id !== v.id))
    if (on && transaction) allocate.mutate(v.id)
    else setRows(on ? { ...next, [v.id]: EMPTY } : next)
  }
  const parts = transaction ? PARTS.slice(0, 3) : PARTS
  return (
    <>
      <div className="row" style={{ marginBottom: 14 }}>
        {transaction ? (
          <>
            <span className="big">
              {transaction.line_date}　入金 {yen(transaction.amount)} 円
            </span>
            <span className="sub">
              {readable(transaction.counterparty ?? transaction.description)}
            </span>
          </>
        ) : (
          <>
            <label className="row">
              日付
              <input
                type="date"
                className="in"
                required
                value={day}
                onChange={(e) => e.target.value && setDay(e.target.value)}
              />
            </label>
            <span className="lb">入金した科目</span>
            <AccountSelect
              label="入金した科目"
              categories={['ASSET', 'LIABILITY', 'EQUITY']}
              value={account}
              onChange={(value) => value && setAccount(value)}
            />
          </>
        )}
        <span className="lb">取引先</span>
        <PartnerSelect
          label="取引先"
          empty="選んでください"
          value={partner}
          onChange={(value) => {
            setPartner(value)
            setRows({})
          }}
        />
      </div>
      {!transaction && (
        <p className="sub sm">
          貸倒れにするのは、債務の免除や、相手の資産の状況から全額を回収できないことが明らかになったときなどです。貸倒れだけなら「入金から」を空にします。
        </p>
      )}
      <ErrorNote error={error ?? allocate.error} />
      {partner && data && invoices.length === 0 && (
        <p className="sub">この取引先に、残高のある請求はありません。</p>
      )}
      {invoices.length > 0 && (
        <table>
          <thead>
            <tr>
              <th />
              <th>請求</th>
              <th>発生日</th>
              <th className="n">残高</th>
              {parts.map((p) => (
                <th key={p} className="n">
                  {LABELS[p]}
                </th>
              ))}
              <th className="n">消込の後の残高</th>
            </tr>
          </thead>
          <tbody>
            {invoices.map((v) => {
              const row = rows[v.id]
              const left = v.balance_amount - reduced(v.id)
              const name = v.invoice_no ?? v.accrual_date
              return (
                <tr key={v.id} className={row ? 'on' : ''}>
                  <td>
                    <input
                      type="checkbox"
                      aria-label={`${name} に割り当てる`}
                      checked={row !== undefined}
                      onChange={(e) => toggle(v, e.target.checked)}
                    />
                  </td>
                  <td className="b">{v.invoice_no}</td>
                  <td>{v.accrual_date}</td>
                  <td className="n">{yen(v.balance_amount)}</td>
                  {parts.map((p) => (
                    <td key={p} className="n">
                      <input
                        className="in num"
                        style={{ width: 110 }}
                        inputMode="numeric"
                        aria-label={`${name} の${LABELS[p]}`}
                        placeholder="0"
                        disabled={!row}
                        readOnly={allocate.isPending}
                        value={row?.[p] ?? ''}
                        onChange={(e) =>
                          setRows({ ...rows, [v.id]: { ...EMPTY, ...row, [p]: e.target.value } })
                        }
                      />
                    </td>
                  ))}
                  <td className={`n b ${left < 0 ? 'err' : ''}`}>{yen(left)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      )}
      <div className="row end" style={{ margin: '12px 0' }} aria-live="polite">
        <span>
          割り当て <b>{yen(allocated)}</b>
        </span>
        {transaction && (
          <>
            <span>
              入金 <b>{yen(transaction.amount)}</b>
            </span>
            <span>
              差額 <b>{yen(rest)}</b>
            </span>
            {rest === 0 && <span className="tag ok">一致</span>}
          </>
        )}
      </div>
      {isOver && (
        <p className="err" role="alert">
          割り当てが、請求の残高を超えています。
        </p>
      )}
      {rest > 0 && used.length > 0 && (
        <div className="row" style={{ marginBottom: 10 }}>
          <span className="lb">請求より多い入金 {yen(rest)} 円の科目</span>
          <AccountSelect
            label="請求より多い入金の科目"
            categories={['LIABILITY', 'REVENUE', 'EQUITY']}
            value={extra}
            onChange={setExtra}
          />
          <span className="sub sm">先に受け取った代金なら、前受金にします。</span>
        </div>
      )}
      {used.some((v) => amount(v.id, 'fee_amount') > 0) && (
        <div className="row" style={{ marginBottom: 10 }}>
          <label className="row">
            手数料の扱い
            <select
              className="in"
              value={feeAs}
              onChange={(e) => setFeeAs(e.target.value as typeof feeAs)}
            >
              <option value="fees">支払手数料</option>
              <option value="discount">売上の値引き</option>
            </select>
          </label>
          {feeAs === 'fees' && (
            <label className="row">
              消費税の控除の根拠
              <select
                className="in"
                value={feeStatus ?? ''}
                onChange={(e) => setFeeStatus((e.target.value || null) as typeof feeStatus)}
              >
                <option value="">請求先の適格請求書は無い</option>
                <option value="QUALIFIED">請求先の適格請求書あり</option>
                <option value="LEDGER_ONLY">帳簿だけでよい取引（少額特例）</option>
              </select>
            </label>
          )}
        </div>
      )}
      {needsLossTax && (
        <div className="row" style={{ marginBottom: 10 }}>
          <span className="lb">帳簿の開始日より前の請求の、貸倒れの税区分</span>
          <select
            className="in"
            aria-label="貸倒れの税区分"
            value={lossTax}
            onChange={(e) => setLossTax(e.target.value)}
          >
            <option value="">選んでください</option>
            {LOSS_TAXES.map(([code, name]) => (
              <option key={code} value={code}>
                {name}
              </option>
            ))}
          </select>
        </div>
      )}
      {ready && preview.data && (
        <>
          <h2>作られる仕訳</h2>
          <PreviewTable entry={preview.data.entry} />
        </>
      )}
      {duplicates.length > 0 ? (
        <div className="note wa" role="alert">
          <b>同じ動きを表す仕訳が、すでに登録されている可能性があります。</b>{' '}
          {duplicates.map((id) => (
            <Link key={id} to={`/books/journal-entries?id=${id}`}>
              仕訳を見る
            </Link>
          ))}{' '}
          <button type="button" className="btn s" onClick={() => setAcknowledged(duplicates)}>
            別の入金として消し込む
          </button>
        </div>
      ) : (
        <ErrorNote error={preview.error} />
      )}
      <ErrorNote error={save.error} />
      <div className="row end actions">
        <Link className="btn" to="/books/invoices">
          やめる
        </Link>
        <button
          type="button"
          className="btn pri"
          disabled={!ready || !preview.data || preview.isFetching || save.isPending}
          onClick={() => save.mutate(body)}
        >
          確定する
        </button>
      </div>
    </>
  )
}

function PreviewTable({ entry }: { entry: Schemas['JournalEntry'] }) {
  const debits = entry.lines.filter((l) => l.side === 'DEBIT')
  const credits = entry.lines.filter((l) => l.side === 'CREDIT')
  return (
    <table style={{ maxWidth: 760 }}>
      <thead>
        <tr>
          <th>借方</th>
          <th className="n">金額</th>
          <th style={{ paddingLeft: 40 }}>貸方</th>
          <th className="n">金額</th>
        </tr>
      </thead>
      <tbody>
        {Array.from({ length: Math.max(debits.length, credits.length) }, (_, i) => (
          <tr key={i}>
            <td>{debits[i]?.account_name}</td>
            <td className="n">{debits[i] && yen(debits[i].amount)}</td>
            <td style={{ paddingLeft: 40 }}>{credits[i]?.account_name}</td>
            <td className="n">{credits[i] && yen(credits[i].amount)}</td>
          </tr>
        ))}
      </tbody>
      <tfoot>
        <tr>
          <td className="b">合計</td>
          <td className="n b">{yen(entry.amount)}</td>
          <td />
          <td className="n b">{yen(entry.amount)}</td>
        </tr>
      </tfoot>
    </table>
  )
}
