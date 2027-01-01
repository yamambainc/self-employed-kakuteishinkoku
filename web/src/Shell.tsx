import { useState } from 'react'
import { NavLink, Outlet, useMatch, useNavigate } from 'react-router'

import { toApiError } from './api/client'
import { useHealth, useTransactionCounts, useYears } from './api/hooks'
import { SetupPage } from './books/Setup'
import { ErrorNote, Loading } from './components/ui'
import { TopBar } from './TopBar'
import { storedYear, storeYear, YearContext } from './year'

const NAV = [
  ['/books', 'ホーム'],
  ['/books/imports', '取込'],
  ['/books/transactions', '取引の仕訳'],
  ['/books/journal-entries', '仕訳帳'],
  ['/books/invoices', '売掛金'],
  ['/books/documents', '証憑'],
  ['/books/assets', '固定資産'],
  ['/books/reports', '帳票'],
  ['/books/years', '年分の決算'],
  ['/books/masters', 'マスタ'],
] as const

const METHODS = { EXEMPT: '免税', SIMPLIFIED: '簡易課税', STANDARD: '本則課税' }

export function Shell() {
  const [selected, setSelected] = useState(storedYear)
  // 年分の決算の画面では、URL の年分を選んだ年分にする
  const opened = Number(useMatch('/books/years/:year')?.params.year) || null
  const navigate = useNavigate()
  const years = useYears()
  const health = useHealth()
  const items = years.data?.items ?? []
  if (opened !== null && opened !== selected && items.some((y) => y.year === opened))
    setSelected(opened)
  const year = items.find((y) => y.year === selected) ?? items.at(-1)
  const firstYear = items.find((y) => y.is_first)?.year ?? year?.year
  const counts = useTransactionCounts(year?.year)
  const unposted = counts.data?.unposted ?? 0

  const setYear = (value: number) => {
    storeYear(value)
    if (opened !== null) void navigate(`/books/years/${value}`)
    else setSelected(value)
  }

  return (
    <>
      <TopBar years={items.map((y) => y.year)} year={year?.year} onChange={setYear} />
      {year && (
        <div className="state">
          <span>
            申告の種類 <b>{year.settings.return_type === 'BLUE' ? '青色' : '白色'}</b>
          </span>
          <span>
            消費税 <b>{METHODS[year.settings.consumption_tax_method]}</b>
          </span>
          <span>
            決算 <b>{year.state === 'OPEN' ? '未締め' : '締め済み'}</b>
          </span>
          <span>
            未仕訳 <b>{unposted} 件</b>
          </span>
        </div>
      )}
      {(health.data?.problems.length ?? 0) > 0 && (
        <div className="note bad" role="alert" style={{ margin: '10px 20px' }}>
          <b>データの検査で誤りが見つかりました。</b>バックアップを残し、入力を止めてください。
          {health.data?.problems.map((p) => `（${p.code}: ${p.count} 件）`)}
        </div>
      )}
      {years.isPending && (
        <main>
          <Loading />
        </main>
      )}
      {years.error && !years.data && (
        <main>
          <ErrorNote error={toApiError(years.error)} />
          <button type="button" className="btn" onClick={() => void years.refetch()}>
            もう一度読み込む
          </button>
        </main>
      )}
      {years.data && !year && (
        <main>
          <SetupPage />
        </main>
      )}
      {year && firstYear !== undefined && (
        <YearContext value={{ year, firstYear, isOpen: year.state === 'OPEN', setYear }}>
          <div className="wrap">
            <nav className="side" aria-label="決算の画面">
              {NAV.map(([to, label]) => (
                <NavLink
                  key={to}
                  to={to === '/books/years' ? `${to}/${year.year}` : to}
                  end={to === '/books'}
                >
                  {label}
                  {to === '/books/transactions' && unposted > 0 && <i>{unposted}</i>}
                </NavLink>
              ))}
            </nav>
            <main key={year.year}>
              <Outlet />
            </main>
          </div>
        </YearContext>
      )}
    </>
  )
}
