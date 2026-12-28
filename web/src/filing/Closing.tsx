import { Link } from 'react-router'

import { filingApi, unwrap, type FilingSchemas } from '../api/client'
import { useImportPreview } from '../api/filing-hooks'
import { useCommand } from '../api/hooks'
import { ErrorNote, Loading } from '../components/ui'
import { dateOf, yen } from '../format'
import { isLatest, useFiling } from './context'
import type { Tab } from './Year'

type Closing = FilingSchemas['ImportedClosing']
export const METHODS = { EXEMPT: '免税', SIMPLIFIED: '簡易課税', STANDARD: '本則課税' }

const FIGURES = [
  ['revenue_amount', '収入'],
  ['expense_amount', '経費'],
  ['income_before_deductions_amount', '控除前の所得'],
  ['withheld_amount', '源泉徴収税額'],
] as const

/** 決算の金額のもとを見る、決算の画面。今の帳簿の金額を示す。 */
const REPORTS = {
  revenue_amount: '/books/reports?tab=income',
  expense_amount: '/books/reports?tab=income',
  income_before_deductions_amount: '/books/reports?tab=income',
  withheld_amount: '/books/invoices?tab=all',
} as const

export const settingNames = (x: Closing): string =>
  [
    x.return_type === 'BLUE' ? '青色' : '白色',
    METHODS[x.consumption_tax_method],
    x.tax_accounting === 'INCLUDED' ? '税込' : '税抜',
  ].join(' / ')

const versionName = (x: Closing) => (x.kind === 'TRIAL' ? '試算' : `版 ${x.revision ?? ''}`)

export function ClosingTab({ go }: { go: (tab: Tab) => void }) {
  const { year, isOpen, status } = useFiling()
  const available = status?.available ?? null
  const canImport = isOpen && available !== null && !isLatest(status?.status)
  const preview = useImportPreview(year.year, canImport ? available.snapshot_id : null)
  const take = useCommand((body: FilingSchemas['ImportInput'], key) =>
    unwrap(
      filingApi.POST('/api/filing/v1/filing-years/{year}/closing-imports', {
        params: { path: { year: year.year }, header: key },
        body,
      }),
    ),
  )
  if (!status) return <Loading />
  const imported = status.imported
  const next = canImport ? preview.data?.closing : undefined
  return (
    <>
      <Message />
      <ErrorNote error={preview.error} />
      {canImport && !next && !preview.error && <Loading />}
      {(imported ?? next) && <Comparison before={imported} next={next} />}
      {next && (
        <div className="row end" style={{ marginTop: 16 }}>
          <button
            type="button"
            className="btn pri"
            disabled={take.isPending}
            onClick={() => take.mutate({ kind: 'FINAL', snapshot_id: next.snapshot_id })}
          >
            この決算を取り込む
          </button>
        </div>
      )}
      <ErrorNote error={take.error} />
      {(take.data?.invalidated.length ?? 0) > 0 && (
        <div className="note wa" role="status">
          決算が変わったので、もう一度答えてもらう確認が {take.data?.invalidated.length}{' '}
          つあります。
        </div>
      )}
      {isOpen && !available && status.status !== 'UNKNOWN' && (
        <section aria-label="締める前の見込み">
          <h2>締める前の見込み</h2>
          <div className="row">
            <button
              type="button"
              className="btn"
              disabled={take.isPending}
              onClick={() => take.mutate({ kind: 'TRIAL' })}
            >
              {imported?.kind === 'TRIAL' ? '試算を取り直す' : '試算を取り込む'}
            </button>
            <span className="sub">
              締める前の帳簿で、税額の見込みを計算します。申告の確定には使えません。
            </span>
          </div>
        </section>
      )}
      {imported && !canImport && (
        <div className="row end" style={{ marginTop: 16 }}>
          <button type="button" className="btn pri" onClick={() => go('settings')}>
            設定へ
          </button>
        </div>
      )}
    </>
  )
}

function Message() {
  const { year, isOpen, status } = useFiling()
  const link = <Link to={`/books/years/${year.year}?tab=close`}>決算の画面を開く</Link>
  if (!isOpen && status && !isLatest(status.status) && status.status !== 'UNKNOWN')
    return (
      <div className="note wa">
        <b>確定した後に、決算が変わりました。</b>
        申告の書類を作り直す必要があります。「5
        確定と書類」で確定を解除してから、取り込み直してください。
      </div>
    )
  switch (status?.status) {
    case 'NEWER_AVAILABLE':
      return (
        <div className="note wa">
          <b>新しい決算があります。</b>
          取り込むまで、申告は確定できません。申告の金額も変わりません。
        </div>
      )
    case 'FINAL_AVAILABLE':
      return (
        <div className="note wa">
          <b>確定した決算があります。</b>今は試算を使っています。取り込むと、申告を確定できます。
        </div>
      )
    case 'WITHDRAWN':
      return (
        <div className="note wa">
          <b>決算の締めが解除されています。</b>
          締め直してから、もう一度取り込んでください。申告の金額は変わりません。{link}
        </div>
      )
    case 'NOT_FOUND':
      return (
        <div className="note bad" role="alert">
          <b>取り込んだ決算が、決算サービスにありません。</b>
          決算サービスが、古いバックアップの状態に戻っていることがあります。その決算を締めた後に取った、決算のバックアップがあれば、
          <code>./restore.sh &lt;名前&gt; books</code>{' '}
          で決算だけを戻せます。下の決算を取り込むときは、締めた日と金額を比べて選んでください。
        </div>
      )
    case 'TRIAL_OUTDATED':
      return (
        <div className="note wa">
          <b>帳簿が変わりました。</b>試算を取り直すと、今の帳簿の見込みになります。
        </div>
      )
    case 'UNKNOWN':
      return (
        <div className="note wa">
          決算サービスから応答が無かったので、取り込んだ決算が最新かを確認できません。
        </div>
      )
    case 'NOT_IMPORTED':
      return status.available ? (
        <p>締めた決算を取り込みます。金額を確かめてください。</p>
      ) : (
        <p>
          {year.year} 年分の決算は、まだ締めていません。{link}
        </p>
      )
    default:
      return null
  }
}

function Comparison({ before, next }: { before: Closing | null; next: Closing | undefined }) {
  const shown = [before, next].filter((x): x is Closing => !!x)
  const both = before && next
  const day = (x: Closing) =>
    x.snapshot_created_at ? dateOf(x.snapshot_created_at) : '締めていない'
  return (
    <table aria-label="決算の金額">
      <thead>
        <tr>
          <th />
          {before && <th className="n">取り込んだ決算　{versionName(before)}</th>}
          {next && (
            <th className="n">
              {before ? '新しい決算' : '締めた決算'}　{versionName(next)}
            </th>
          )}
          {both && <th className="n">差</th>}
        </tr>
      </thead>
      <tbody>
        <tr>
          <td className="sub">締めた日</td>
          {shown.map((x) => (
            <td key={x.id} className="n">
              {day(x)}
            </td>
          ))}
          {both && <td />}
        </tr>
        <tr>
          <td className="sub">決算の設定</td>
          {shown.map((x) => (
            <td key={x.id} className="n">
              {settingNames(x)}
            </td>
          ))}
          {both && (
            <td className="n">{settingNames(before) !== settingNames(next) && '変わりました'}</td>
          )}
        </tr>
        {FIGURES.map(([key, label]) => (
          <tr
            key={key}
            style={key === 'income_before_deductions_amount' ? { fontWeight: 700 } : undefined}
          >
            <td>{label}</td>
            {shown.map((x) => (
              <td key={x.id} className="n">
                <Link to={REPORTS[key]}>{yen(x.figures[key])}</Link>
              </td>
            ))}
            {both && <td className="n">{yen(next.figures[key] - before.figures[key])}</td>}
          </tr>
        ))}
      </tbody>
    </table>
  )
}
