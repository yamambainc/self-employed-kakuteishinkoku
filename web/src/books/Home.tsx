import type { ReactNode } from 'react'
import { Link } from 'react-router'

import { useEntryCount, useSourceLines, useSources, useTransactionCounts } from '../api/hooks'
import { ErrorNote, Loading } from '../components/ui'
import { useYear } from '../year'

export function HomePage() {
  const { year } = useYear()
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
  const error = counts.error ?? lines.error ?? sources.error ?? undocumented.error
  const loading = [counts, lines, sources, undocumented].some((q) => q.isPending)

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
  if (sources.data?.length === 0)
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
  for (const m of missing)
    add('明細の無い期間', `${m.name}　${m.from} から ${m.to}`, '/books/imports', '取り込む')
  if (undocumented.data)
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
      {!loading && work.length === 0 && <p className="sub">残っている作業はありません。</p>}
      {work.length > 0 && (
        <table>
          <tbody>{work}</tbody>
        </table>
      )}
    </>
  )
}
