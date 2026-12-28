import type { ReactNode } from 'react'
import { Link } from 'react-router'

import {
  useAssetTrend,
  useBalanceSheet,
  useEntryCount,
  useIncomeStatement,
  useOpening,
  useSourceLines,
  useSources,
  useTransactionCounts,
} from '../api/hooks'
import { TrendChart } from '../components/TrendChart'
import { ErrorNote, Loading } from '../components/ui'
import { reportDay, yen } from '../format'
import { useYear } from '../year'
import { NextStep } from './NextStep'
import { trendSeries } from './Reports'

export function HomePage() {
  const { year, isOpen } = useYear()
  const range = { from: `${year.year}-01-01`, to: `${year.year}-12-31` }
  const counts = useTransactionCounts(year.year)
  const lines = useSourceLines({ nature: 'DETAIL', link: 'unlinked', ...range })
  const sources = useSources()
  const undocumented = useEntryCount({
    ...range,
    account_category: 'EXPENSE',
    has_document: false,
    effective_only: true,
  })
  const opening = useOpening(year.year)
  const error = opening.error ?? counts.error ?? lines.error ?? sources.error ?? undocumented.error
  const loading = [opening, counts, lines, sources, undocumented].some((q) => q.isPending)

  const missing = (sources.data ?? []).flatMap((s) =>
    s.missing_periods
      .filter((p) => p.to >= range.from && p.from <= range.to)
      .map((p) => ({ name: s.name, ...p })),
  )
  const work: ReactNode[] = []
  const add = (name: string, amount: string, to: string, action: string) =>
    work.push(
      <tr key={name + amount}>
        <td style={{ width: 220 }}>{name}</td>
        <td className="b">{amount}</td>
        <td className="n">
          <Link className={`btn s ${work.length === 0 ? 'pri' : ''}`} to={to}>
            {action}
          </Link>
        </td>
      </tr>,
    )
  // 開業した年は、残高が無ければ入力しなくてよい
  if (isOpen && year.is_first && !year.is_opening_year && opening.data?.entry === null)
    add('期首残高', 'まだ入力していません', `/books/years/${year.year}?tab=opening`, '入力する')
  if (isOpen && sources.data?.length === 0)
    add('明細', 'まだ取り込んでいません', '/books/imports', '取り込む')
  for (const s of sources.data ?? [])
    if (s.unbooked_count > 0)
      add(
        '取引になっていない明細',
        `${s.name}　${s.unbooked_count} 件`,
        '/books/masters?tab=sources',
        '取込元を保存し直す',
      )
  if (counts.data?.unposted)
    add('未仕訳の取引', `${counts.data.unposted} 件`, '/books/transactions', '仕訳する')
  if (lines.data?.total)
    add('未結付の利用明細', `${lines.data.total} 件`, '/books/transactions?tab=lines', '結び付ける')
  // ここまでの作業が残っている間は、決算に進まない
  const isPosted = work.length === 0
  for (const m of isOpen ? missing : [])
    add('明細の無い期間', `${m.name}　${m.from} から ${m.to}`, '/books/imports', '取り込む')
  if (isOpen && undocumented.data)
    add(
      '証憑の無い経費',
      `${undocumented.data} 件`,
      '/books/journal-entries?undocumented=1',
      '確認する',
    )

  return (
    <>
      <h1>ホーム</h1>
      <h2>残っている作業</h2>
      <ErrorNote error={error} />
      {loading && !error && <Loading />}
      {!loading && isPosted && <NextStep />}
      {!loading && work.length === 0 && <p className="sub">残っている作業はありません。</p>}
      {work.length > 0 && (
        <table>
          <tbody>{work}</tbody>
        </table>
      )}
      <Status />
    </>
  )
}

/** その時点の仕訳から計算した金額。締めた年分では、締めた決算の額とする。 */
function Status() {
  const { year, isOpen } = useYear()
  const day = reportDay(year)
  const start = `${year.year}-01-01`
  const query = { from: start, to: day, include_adjustments: !isOpen }
  const statement = useIncomeStatement(query)
  const sheet = useBalanceSheet(day)
  const trend = useAssetTrend({
    from: start.slice(0, 7),
    to: day.slice(0, 7),
    include_adjustments: !isOpen,
  })
  const receivable = sheet.data?.debits
    .filter((a) => a.report_line === 'ACCOUNTS_RECEIVABLE')
    .reduce((n, a) => n + a.amount, 0)
  const figures = [
    ['売上', statement.data?.revenue_amount],
    ['経費', statement.data?.expense_amount],
    ['所得', statement.data?.income_amount],
    ['売掛金の残り', receivable],
  ] as const
  return (
    <>
      <div className="row" style={{ marginTop: 26, alignItems: 'baseline' }}>
        <h2 style={{ margin: 0 }}>{year.year} 年の状況</h2>
        <span className="sub sm">
          {Number(day.slice(5, 7))} 月 {Number(day.slice(8))} 日まで。決算の仕訳
          {isOpen ? 'は含まない' : 'を含む'}
        </span>
      </div>
      <ErrorNote error={statement.error ?? sheet.error ?? trend.error} />
      <dl className="figures">
        {figures.map(([name, amount]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>{amount === undefined ? '' : yen(amount)}</dd>
          </div>
        ))}
      </dl>
      <div className="row" style={{ marginTop: 26 }}>
        <h2 style={{ margin: 0 }}>資産推移</h2>
        <span className="grow" />
        <Link to="/books/reports?tab=trend">帳票で見る</Link>
      </div>
      {trend.data && trend.data.points.length > 0 && (
        <TrendChart
          months={trend.data.points.map((p) => p.month)}
          series={trendSeries(trend.data.points)}
          height={230}
        />
      )}
    </>
  )
}
