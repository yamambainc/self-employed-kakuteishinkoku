import { Fragment, useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import type { Schemas } from '../api/client'
import { useAssetTrend, useBalanceSheet, useIncomeStatement, useLedger } from '../api/hooks'
import { AccountSelect } from '../components/selects'
import { COLORS, TrendChart } from '../components/TrendChart'
import { DateRange, ErrorNote, Loading, Tabs } from '../components/ui'
import { monthEnd, reportDay, yen } from '../format'
import { useYear } from '../year'

type Tab = 'balance' | 'income' | 'trend' | 'ledger'
const TABS: [Tab, string][] = [
  ['balance', '貸借対照表'],
  ['income', '損益計算書'],
  ['trend', '資産推移'],
  ['ledger', '総勘定元帳'],
]

export function ReportsPage() {
  const [params, setParams] = useSearchParams()
  const tab = TABS.find(([key]) => key === params.get('tab'))?.[0] ?? 'balance'
  return (
    <>
      <h1>帳票</h1>
      <Tabs value={tab} items={TABS} onChange={(next) => setParams({ tab: next })} />
      {tab === 'balance' && <BalanceTab />}
      {tab === 'income' && <IncomeTab />}
      {tab === 'trend' && <TrendTab />}
      {tab === 'ledger' && <LedgerTab key={params.toString()} />}
    </>
  )
}

const ledgerPath = (account: string, from: string, to: string) =>
  `/books/reports?tab=ledger&account=${account}&from=${from}&to=${to}`

function BalanceTab() {
  const { year } = useYear()
  const [day, setDay] = useState(reportDay(year))
  const { data, error } = useBalanceSheet(day)
  const ledger = (code: string) => ledgerPath(code, `${year.year}-01-01`, day)
  const income = [
    data && (
      <tr key="income">
        <td>
          所得（{year.settings.return_type === 'BLUE' ? '青色申告特別控除' : '専従者控除'}の前）
        </td>
        <td className="n">
          <Link to="/books/reports?tab=income">{yen(data.income_amount)}</Link>
        </td>
      </tr>
    ),
  ]
  const side = (rows: Schemas['AccountAmount'][]) =>
    rows.map((r) => (
      <tr key={r.account_code}>
        <td>{r.account_name}</td>
        <td className="n">
          <Link to={ledger(r.account_code)}>{yen(r.amount)}</Link>
        </td>
      </tr>
    ))
  return (
    <>
      <div className="row" style={{ marginBottom: 14 }}>
        <label className="row">
          日付
          <input
            type="date"
            className="in"
            required
            min={`${year.year}-01-01`}
            max={`${year.year}-12-31`}
            value={day}
            onChange={(e) => e.target.value && setDay(e.target.value)}
          />
        </label>
        {data?.is_balanced && <span className="tag ok">貸借 一致</span>}
      </div>
      <ErrorNote error={error} />
      {!data && !error && <Loading />}
      {data && !data.is_balanced && (
        <div className="note bad" role="alert">
          <b>貸借が一致しません。</b>差額 {yen(Math.abs(data.debit_total - data.credit_total))} 円
        </div>
      )}
      {data?.is_opening_provisional && (
        <p className="sub">前の年分を締めていないため、期首の残高は変わることがあります。</p>
      )}
      {data && (
        <div className="pair">
          <Side title="資産の部" total={data.debit_total}>
            {side(data.debits)}
          </Side>
          <Side title="負債・資本の部" total={data.credit_total}>
            {[...side(data.credits), ...income]}
          </Side>
        </div>
      )}
      <p className="sub sm">金額を選ぶと、もとになった仕訳の一覧に移ります。</p>
    </>
  )
}

function Side({
  title,
  total,
  children,
}: {
  title: string
  total: number
  children: React.ReactNode
}) {
  return (
    <table>
      <thead>
        <tr>
          <th>{title}</th>
          <th className="n">金額</th>
        </tr>
      </thead>
      <tbody>{children}</tbody>
      <tfoot>
        <tr>
          <td className="b">合計</td>
          <td className="n b">{yen(total)}</td>
        </tr>
      </tfoot>
    </table>
  )
}

// 仕入と在庫が無ければ、売上原価の合計の行は出さない
const GOODS = ['OPENING_INVENTORY', 'PURCHASES', 'CLOSING_INVENTORY']
const COST = ['COST_SUBTOTAL', 'COST_OF_SALES', 'GROSS_PROFIT']

/** 科目が 1 つで、行と同じ名前なら、内訳を出さない。 */
const isPlain = (row: Schemas['StatementRow']) =>
  row.accounts.length === 1 && row.accounts[0]?.account_name === row.name

function IncomeTab() {
  const { year } = useYear()
  const [from, setFrom] = useState(`${year.year}-01-01`)
  const [to, setTo] = useState(reportDay(year))
  const [adjusted, setAdjusted] = useState(true)
  const [monthly, setMonthly] = useState(false)
  const { data, error } = useIncomeStatement({ from, to, include_adjustments: adjusted })
  const hasGoods = data?.rows.some((r) => GOODS.includes(r.key) && r.accounts.length > 0) ?? false
  const amounts = (row: { amount: number; monthly: number[] }, account?: string) => (
    <>
      {monthly &&
        row.monthly.map((v, i) => {
          const month = data?.months[i] ?? ''
          const [first, last] = [`${month}-01`, monthEnd(month)]
          return (
            <td key={month} className="n">
              {account && v !== 0 ? (
                // 期間の端の月では、期間の中だけを見る
                <Link to={ledgerPath(account, first < from ? from : first, last > to ? to : last)}>
                  {yen(v)}
                </Link>
              ) : (
                yen(v)
              )}
            </td>
          )
        })}
      <td className="n">
        {account ? (
          <Link to={ledgerPath(account, from, to)}>{yen(row.amount)}</Link>
        ) : (
          yen(row.amount)
        )}
      </td>
    </>
  )
  return (
    <>
      <div className="row" style={{ marginBottom: 14 }}>
        <DateRange
          label="期間"
          from={from}
          to={to}
          onChange={(a, b) => {
            if (a) setFrom(a)
            if (b) setTo(b)
          }}
        />
        <label className="plain">
          <input type="checkbox" checked={monthly} onChange={(e) => setMonthly(e.target.checked)} />
          月ごとの列を出す
        </label>
        <Adjustments value={adjusted} onChange={setAdjusted} />
      </div>
      <ErrorNote error={error} />
      {!data && !error && <Loading />}
      {data && (
        <div className="wide-table">
          <table style={{ maxWidth: monthly ? undefined : 620 }}>
            <thead>
              <tr>
                <th>科目</th>
                {monthly &&
                  data.months.map((m) => (
                    <th key={m} className="n">
                      {Number(m.slice(5))} 月
                    </th>
                  ))}
                <th className="n">{monthly ? '合計' : '金額'}</th>
              </tr>
            </thead>
            <tbody>
              {data.rows
                .filter((r) =>
                  r.is_total ? hasGoods || !COST.includes(r.key) : r.accounts.length > 0,
                )
                .map((r) => (
                  <Fragment key={r.key}>
                    <tr className={r.is_total ? 'total' : ''}>
                      <td>{r.name}</td>
                      {amounts(r, isPlain(r) ? r.accounts[0]?.account_code : undefined)}
                    </tr>
                    {/* 行の名前と違う科目は、内訳を示す */}
                    {!isPlain(r) &&
                      r.accounts.map((a) => (
                        <tr key={a.account_code} className="detail">
                          <td>{a.account_name}</td>
                          {amounts(a, a.account_code)}
                        </tr>
                      ))}
                  </Fragment>
                ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}

function Adjustments({ value, onChange }: { value: boolean; onChange: (value: boolean) => void }) {
  return (
    <label className="plain">
      <input type="checkbox" checked={value} onChange={(e) => onChange(e.target.checked)} />
      決算の仕訳を含める
    </label>
  )
}

function TrendTab() {
  const { year } = useYear()
  const [from, setFrom] = useState(`${year.year}-01`)
  const [to, setTo] = useState(reportDay(year).slice(0, 7))
  const [show, setShow] = useState('')
  // 締めた年分では、締めた決算の額に合わせる
  const [adjusted, setAdjusted] = useState(year.state === 'CLOSED')
  const { data, error } = useAssetTrend({ from, to, include_adjustments: adjusted })
  const account = data?.accounts.find((a) => a.account_code === show)
  const months = data?.points.map((p) => p.month) ?? []
  const series = account
    ? [{ name: account.account_name, color: COLORS.asset, values: account.amounts }]
    : trendSeries(data?.points ?? [])
  return (
    <>
      <div className="row" style={{ marginBottom: 14 }}>
        <span className="lb">期間</span>
        <input
          type="month"
          className="in"
          aria-label="期間の始まり"
          value={from}
          onChange={(e) => e.target.value && setFrom(e.target.value)}
        />
        <span className="sub">〜</span>
        <input
          type="month"
          className="in"
          aria-label="期間の終わり"
          value={to}
          onChange={(e) => e.target.value && setTo(e.target.value)}
        />
        <label className="row">
          表示
          <select className="in" value={show} onChange={(e) => setShow(e.target.value)}>
            <option value="">合計</option>
            {data?.accounts.map((a) => (
              <option key={a.account_code} value={a.account_code}>
                {a.account_name}
              </option>
            ))}
          </select>
        </label>
        <Adjustments value={adjusted} onChange={setAdjusted} />
      </div>
      <ErrorNote error={error} />
      {!data && !error && <Loading />}
      {data && months.length === 0 && <p className="sub">この期間の年分は、作成していません。</p>}
      {months.length > 0 && (
        <>
          <TrendChart months={months} series={series} />
          <table>
            <thead>
              <tr>
                <th>月末</th>
                {tableOrder(series).map((s) => (
                  <th key={s.name} className="n">
                    {s.name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {months
                .map((m, i) => (
                  <tr key={m}>
                    <td>{m}</td>
                    {tableOrder(series).map((s) => (
                      <td key={s.name} className="n">
                        {yen(s.values[i] ?? 0)}
                      </td>
                    ))}
                  </tr>
                ))
                .toReversed()}
            </tbody>
          </table>
        </>
      )}
      <p className="sub sm">
        資産には、事業主貸を含めません。
        {adjusted
          ? '減価償却などの決算の仕訳は、決算の月にまとめて現れます。'
          : '前の年分の決算の仕訳は、次の年の 1 月の残高に現れます。'}
      </p>
    </>
  )
}

export const trendSeries = (points: Schemas['TrendPoint'][]) => [
  { name: '資産', color: COLORS.asset, values: points.map((p) => p.asset_amount) },
  { name: '純資産', color: COLORS.net, values: points.map((p) => p.net_amount) },
  { name: '負債', color: COLORS.liability, values: points.map((p) => p.liability_amount) },
]

/** 表では、資産から負債を引いた額が純資産になる順に並べる。 */
const tableOrder = <T extends { name: string }>(series: T[]): T[] =>
  series.toSorted((a, b) => Number(a.name === '純資産') - Number(b.name === '純資産'))

function LedgerTab() {
  const { year } = useYear()
  const [params] = useSearchParams()
  const [account, setAccount] = useState(params.get('account') ?? 'ordinary_deposit')
  // 年分を切り替えたら、前の年分の期間は使わない
  const given = (name: string) => {
    const day = params.get(name)
    return day?.startsWith(`${year.year}-`) ? day : null
  }
  const [from, setFrom] = useState(given('from') ?? `${year.year}-01-01`)
  const [to, setTo] = useState(given('to') ?? `${year.year}-12-31`)
  const { data, error } = useLedger({ account, from, to })
  return (
    <>
      <div className="row" style={{ marginBottom: 14 }}>
        <span className="lb">科目</span>
        <AccountSelect
          label="元帳の科目"
          value={account}
          onChange={(value) => value && setAccount(value)}
        />
        <DateRange
          label="期間"
          from={from}
          to={to}
          onChange={(a, b) => {
            if (a) setFrom(a)
            if (b) setTo(b)
          }}
        />
        <span className="grow" />
        <LedgerFiles name="ledger" />
      </div>
      <ErrorNote error={error} />
      {!data && !error && <Loading />}
      {data && (
        <table>
          <thead>
            <tr>
              <th>取引日</th>
              <th className="n">仕訳</th>
              <th>相手科目</th>
              <th>摘要</th>
              <th className="n">借方</th>
              <th className="n">貸方</th>
              <th className="n">残高</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td />
              <td />
              <td className="sub">{from.endsWith('-01-01') ? '期首残高' : '前からの残高'}</td>
              <td colSpan={3} />
              <td className="n">{yen(data.opening_amount)}</td>
            </tr>
            {data.rows.map((r, i) => (
              <tr key={`${r.entry.id}-${i}`}>
                <td className="nowrap">{r.entry_date}</td>
                <td className="n">
                  <Link to={`/books/journal-entries?id=${r.entry.id}`}>{r.entry.entry_no}</Link>
                </td>
                <td>{r.counter_accounts.join('、')}</td>
                <td>
                  {[r.partner_name, r.description].filter(Boolean).join('　')}{' '}
                  {r.reverses_entry_no !== null && (
                    <span className="tag wa">仕訳 {r.reverses_entry_no} の反対仕訳</span>
                  )}
                </td>
                <td className="n">{r.side === 'DEBIT' && yen(r.amount)}</td>
                <td className="n">{r.side === 'CREDIT' && yen(r.amount)}</td>
                <td className="n">{yen(r.balance_amount)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <td className="b" colSpan={4}>
                合計
              </td>
              <td className="n b">{yen(data.debit_total)}</td>
              <td className="n b">{yen(data.credit_total)}</td>
              <td className="n b">{yen(data.closing_amount)}</td>
            </tr>
          </tfoot>
        </table>
      )}
    </>
  )
}

const FILES = {
  journal: '仕訳帳',
  ledger: '総勘定元帳',
  'receivable-ledger': '売掛帳',
  'fixed-asset-register': '固定資産台帳',
}

/** 帳簿の 1 年分のファイル。 */
export function LedgerFiles({ name }: { name: keyof typeof FILES }) {
  const { year } = useYear()
  const url = `/api/books/v1/fiscal-years/${year.year}/ledgers/${name}`
  return (
    <span className="row">
      {(['pdf', 'csv'] as const).map((format) => (
        <a
          key={format}
          className="btn s"
          href={`${url}?format=${format}`}
          aria-label={`${FILES[name]}の ${format.toUpperCase()}`}
        >
          {format.toUpperCase()}
        </a>
      ))}
    </span>
  )
}
