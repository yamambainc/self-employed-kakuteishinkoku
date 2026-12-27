import { useState } from 'react'
import { NavLink, Outlet, useMatch, useNavigate } from 'react-router'

import { filingApi, toApiError, unwrap } from '../api/client'
import { useClosingStatus, useFilingYears } from '../api/filing-hooks'
import { useCommand, useYears } from '../api/hooks'
import { ErrorNote, Loading } from '../components/ui'
import { TopBar } from '../TopBar'
import { storedYear, storeYear } from '../year'
import { FilingContext, STATUS_NAMES } from './context'
import { FilingTaxRulesPage } from './TaxRules'

export function FilingShell() {
  const navigate = useNavigate()
  // 年分を作る前でも見られる
  const isRules = useMatch('/filing/tax-rules') !== null
  const opened = Number(useMatch('/filing/years/:year')?.params.year) || null
  const [fallback, setFallback] = useState(() => storedYear() ?? new Date().getFullYear())
  const filing = useFilingYears()
  // 決算サービスが止まっていても、申告の画面は使える
  const books = useYears()
  const made = filing.data ?? []
  const known = [...made.map((y) => y.year), ...(books.data?.items ?? []).map((y) => y.year)]
  const wanted = opened ?? fallback
  const years = [...new Set([...known, ...(opened || known.length === 0 ? [wanted] : [])])].sort()
  const selected = years.includes(wanted) ? wanted : (years.at(-1) ?? wanted)
  const year = made.find((y) => y.year === selected)
  const { data: status } = useClosingStatus(selected, year !== undefined)
  const imported = status?.imported

  const setYear = (value: number) => {
    storeYear(value)
    if (isRules) setFallback(value)
    else void navigate(`/filing/years/${value}`)
  }

  return (
    <div className="filing">
      <TopBar years={years} year={selected} onChange={setYear} />
      {year && (
        <div className="state">
          <span>
            申告 <b>{year.state === 'OPEN' ? '未確定' : '確定済み'}</b>
          </span>
          <span>
            取り込んだ決算{' '}
            <b>
              {!year.active_import_id
                ? 'なし'
                : !imported
                  ? ''
                  : imported.kind === 'TRIAL'
                    ? '試算'
                    : `確定 版 ${imported.revision ?? ''}`}
            </b>
          </span>
          {status && status.status !== 'NOT_IMPORTED' && (
            <span>
              決算サービスとの照合{' '}
              <span className={`tag ${STATUS_NAMES[status.status][0]}`}>
                {STATUS_NAMES[status.status][1]}
              </span>
            </span>
          )}
        </div>
      )}
      <div className="wrap">
        <nav className="side" aria-label="申告の画面">
          <NavLink to={`/filing/years/${selected}`}>年分の申告</NavLink>
          <NavLink to="/filing/tax-rules">税マスタ</NavLink>
        </nav>
        <main key={selected}>
          {filing.isPending && <Loading />}
          {filing.error && !filing.data && (
            <>
              <ErrorNote error={toApiError(filing.error)} />
              <button type="button" className="btn" onClick={() => void filing.refetch()}>
                もう一度読み込む
              </button>
            </>
          )}
          {isRules && <FilingTaxRulesPage year={selected} />}
          {!isRules && filing.data && !year && <Start year={selected} />}
          {!isRules && year && (
            <FilingContext value={{ year, isOpen: year.state === 'OPEN', status }}>
              {opened ? <Outlet /> : <Open year={selected} />}
            </FilingContext>
          )}
        </main>
      </div>
    </div>
  )
}

/** 年分を決めずに開いたとき。 */
function Open({ year }: { year: number }) {
  return (
    <>
      <h1>申告</h1>
      <NavLink className="btn pri" to={`/filing/years/${year}`}>
        {year} 年分の申告を開く
      </NavLink>
    </>
  )
}

function Start({ year }: { year: number }) {
  const navigate = useNavigate()
  const create = useCommand(
    (input: { year: number }, key) =>
      unwrap(
        filingApi.POST('/api/filing/v1/filing-years', { params: { header: key }, body: input }),
      ),
    (made) => {
      storeYear(made.year)
      void navigate(`/filing/years/${made.year}`)
    },
  )
  return (
    <>
      <h1>{year} 年分の申告</h1>
      <p>
        この年分の申告は、まだ始めていません。前の年分があれば、氏名や家族などの、金額でない情報を写します。
      </p>
      <ErrorNote error={create.error} />
      <button
        type="button"
        className="btn pri"
        disabled={create.isPending}
        onClick={() => create.mutate({ year })}
      >
        {year} 年分の申告を始める
      </button>
    </>
  )
}
