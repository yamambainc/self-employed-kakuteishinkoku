import { useState } from 'react'
import { Link } from 'react-router'

import { api, unwrap, type Schemas } from '../api/client'
import {
  useClosingCheck,
  useCommand,
  useIncomeStatement,
  useSnapshots,
  useStatementGaps,
} from '../api/hooks'
import { BackupNotice } from '../components/BackupNotice'
import { ReasonDialog } from '../components/Reason'
import { ErrorNote, Loading } from '../components/ui'
import { dateOf, dayInYear, yen } from '../format'
import { useYear } from '../year'
import { NextStep } from './NextStep'
import { LedgerFiles } from './Reports'

const STATUS = {
  OK: ['ok', '問題なし'],
  NOTICE: ['wa', '締められる'],
  BLOCKER: ['bad', '締められない'],
} as const
const LEDGERS = [
  ['journal', '仕訳帳'],
  ['ledger', '総勘定元帳'],
  ['receivable-ledger', '売掛帳'],
  ['fixed-asset-register', '固定資産台帳'],
] as const

export function CloseTab() {
  const { year, isOpen } = useYear()
  return (
    <>
      {!isOpen && <NextStep />}
      {isOpen ? <Checks /> : <Closed />}
      <Versions />
      {!isOpen && (
        <p className="sub sm">
          <Link to={`/books/years/${year.year}?tab=settings`}>次の年分を作る</Link>
          と、期首残高は、この年分の終わりの残高から自動で計算します。
        </p>
      )}
    </>
  )
}

function Checks() {
  const { year } = useYear()
  const { data, error } = useClosingCheck(year.year)
  const [showAll, setShowAll] = useState(false)
  const statement = useIncomeStatement({
    from: `${year.year}-01-01`,
    to: `${year.year}-12-31`,
    include_adjustments: true,
  })
  const close = useCommand((_: null, key) =>
    unwrap(
      api.POST('/api/books/v1/fiscal-years/{year}/close', {
        params: { path: { year: year.year }, header: key },
        body: {},
      }),
    ),
  )
  const blockers = data?.items.filter((x) => x.status === 'BLOCKER').length ?? 0
  const passed = data?.items.filter((x) => x.status === 'OK').length ?? 0
  const shown = data?.items.filter((x) => showAll || x.status !== 'OK') ?? []
  const figures = [
    ['売上', statement.data?.revenue_amount],
    ['経費', statement.data?.expense_amount],
    ['控除前の所得', statement.data?.income_amount],
  ] as const
  return (
    <>
      <h2>締めの前の検査</h2>
      <ErrorNote error={error} />
      {!data && !error && <Loading />}
      {data && (
        <>
          {blockers > 0 && (
            <div className="note wa" role="status">
              締められない条件が {blockers} 件残っています。
            </div>
          )}
          <table>
            <tbody>
              {shown.map((x) => (
                <tr key={x.code}>
                  <td style={{ width: 260 }}>{x.name}</td>
                  <td>
                    {x.code === 'missing_statement_periods' && x.count > 0 ? (
                      <Gaps />
                    ) : (
                      <>
                        {x.message} {x.link && <Link to={x.link}>確認する</Link>}
                      </>
                    )}
                  </td>
                  <td className="n" style={{ width: 120 }}>
                    <span className={`tag ${STATUS[x.status][0]}`}>{STATUS[x.status][1]}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p>
            <button type="button" className="link sm" onClick={() => setShowAll(!showAll)}>
              {showAll ? '問題の無いものを隠す' : `問題の無かった ${passed} 件も示す`}
            </button>
          </p>
        </>
      )}
      <h2>締める内容</h2>
      <ErrorNote error={statement.error} />
      <dl className="figures">
        {figures.map(([name, amount]) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>{amount === undefined ? '' : yen(amount)}</dd>
          </div>
        ))}
      </dl>
      <div className="row" style={{ marginTop: 16 }}>
        <button
          type="button"
          className="btn pri"
          disabled={!data?.can_close || close.isPending}
          onClick={() => close.mutate(null)}
        >
          決算を締める
        </button>
        <span className="sub" role="status">
          {close.isPending
            ? '締めて、帳簿とバックアップを保存しています。仕訳が多いと、数十秒かかります。'
            : '締めると、仕訳と設定を変更できなくなります。解除すれば直せます。'}
        </span>
      </div>
      <ErrorNote error={close.error} />
    </>
  )
}

/** 明細の無い期間ごとの直し方と、取引が無かったことの確認。 */
function Gaps() {
  const { year } = useYear()
  const { data = [], error } = useStatementGaps(year.year)
  const confirm = useCommand((gap: Schemas['StatementGap'], key) =>
    unwrap(
      api.POST('/api/books/v1/import-sources/{source_id}/balance-confirmations', {
        params: { path: { source_id: gap.source_id }, header: key },
        body: { covered_from: gap.from, as_of: gap.to, amount: gap.confirm_amount ?? 0 },
      }),
    ),
  )
  const today = dayInYear(year.year)
  return (
    <>
      <ErrorNote error={error ?? confirm.error} />
      {data.map((x) => (
        <div key={x.source_id + x.from} style={{ marginBottom: 8 }}>
          <b>
            {x.source_name}　{x.from} 〜 {x.to}
          </b>
          <div>{x.message}</div>
          {x.confirm_amount !== null && x.to > today && (
            <div className="sub sm">
              まだ終わっていない日があります。年が明けてから明細を取り込むと、残りの取引も入ります。
            </div>
          )}
          <Link to="/books/imports">明細を取り込む</Link>{' '}
          {x.confirm_amount !== null ? (
            <button
              type="button"
              className="btn s"
              disabled={confirm.isPending}
              onClick={() => confirm.mutate(x)}
            >
              取引は無かった（残高 {yen(x.confirm_amount)} 円のまま）
            </button>
          ) : (
            x.can_confirm && <Link to="/books/masters?tab=sources">残高を確かめる</Link>
          )}
        </div>
      ))}
    </>
  )
}

function Closed() {
  const { year } = useYear()
  const { data } = useSnapshots(year.year)
  const [asking, setAsking] = useState(false)
  const current = data?.items.find((x) => x.withdrawn_at === null)
  const isSaved = current !== undefined && current.ledgers.length >= LEDGERS.length * 2
  const reopen = useCommand((reason: string, key) =>
    unwrap(
      api.POST('/api/books/v1/fiscal-years/{year}/reopen', {
        params: { path: { year: year.year }, header: key },
        body: { reason },
      }),
    ),
  )
  const save = useCommand((_: null) =>
    unwrap(
      api.POST('/api/books/v1/fiscal-years/{year}/closing-files', {
        params: { path: { year: year.year } },
      }),
    ),
  )
  return (
    <>
      <div className="note in2">
        <b>締めた年分です。</b>仕訳と設定は変更できません。
      </div>
      {(data?.withholding_difference_amount ?? 0) !== 0 && (
        <div className="note wa">
          締めた後の入金で、源泉徴収税額の合計が、決算より{' '}
          {yen(Math.abs(data?.withholding_difference_amount ?? 0))} 円
          {(data?.withholding_difference_amount ?? 0) > 0 ? '多く' : '少なく'}
          なりました。申告に反映するには、締めを解除して、締め直してください。
        </div>
      )}
      {data?.consumption_tax_difference && (
        <TaxDifference found={data.consumption_tax_difference} />
      )}
      {current?.created_at && (
        <BackupNotice service="books" after={current.created_at} event="締めた" />
      )}
      <h2>帳簿</h2>
      {current && !isSaved && (
        <div className="note wa">
          <b>帳簿のファイルを、すべては保存できていません。</b>
          締めは有効です。保存し直してください。{' '}
          <button
            type="button"
            className="btn s"
            disabled={save.isPending}
            onClick={() => save.mutate(null)}
          >
            {save.isPending ? '保存しています' : '帳簿を保存する'}
          </button>
          <ErrorNote error={save.error} />
        </div>
      )}
      <table style={{ maxWidth: 520 }}>
        <tbody>
          {LEDGERS.map(([name, label]) => (
            <tr key={name}>
              <td>{label}</td>
              <td className="n">
                <LedgerFiles name={name} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="row" style={{ marginTop: 16 }}>
        <button type="button" className="btn" onClick={() => setAsking(true)}>
          締めを解除
        </button>
        <span className="sub">
          解除して直すと、この決算をもとに作った申告の書類を、作り直す必要があります。
        </span>
      </div>
      {asking && (
        <ReasonDialog
          title="締めを解除する"
          text="この決算をもとに作った申告の書類は、作り直す必要があります。今の版は「取り下げ」として残ります。"
          submit="解除する"
          label="解除の理由（必須）"
          pending={reopen.isPending}
          error={reopen.error}
          onClose={() => setAsking(false)}
          onSubmit={(reason) => reopen.mutate(reason)}
        />
      )}
    </>
  )
}

const valueText = (value: number | string) => (typeof value === 'number' ? yen(value) : value)

/** 締めた消費税の額と、今の計算の額の違いと、直す順番。 */
function TaxDifference({ found }: { found: Schemas['ConsumptionTaxDifference'] }) {
  const { year } = useYear()
  const s = year.settings
  // 翌年の経費にする年分には、消費税の仕訳が無い
  const hasEntry = s.tax_accounting === 'EXCLUDED' || s.tax_accrued_in !== 'NEXT_YEAR'
  // 税額が同じなら、登録した仕訳はそのまま使える
  const isTaxChanged = found.closed_annual_amount !== found.current_annual_amount
  return (
    <div className="note wa">
      {isTaxChanged ? (
        <>
          <b>締めた後に計算が変わったため、消費税の額が違います。</b>
          <div>
            締めた額 {yen(found.closed_annual_amount)} 円、今の計算の額{' '}
            {yen(found.current_annual_amount)} 円（どちらも 1 年分の税額）
          </div>
        </>
      ) : (
        <>
          <b>締めた後に計算が変わったため、消費税の申告書の欄の値が違います。</b>
          <div>納める額は変わりません。</div>
          <table aria-label="消費税の値の違い" style={{ maxWidth: 640, margin: '6px 0' }}>
            <thead>
              <tr>
                <th>項目</th>
                <th className="n">締めた値</th>
                <th className="n">今の計算の値</th>
              </tr>
            </thead>
            <tbody>
              {found.items.map((x) => (
                <tr key={x.name}>
                  <td>{x.name}</td>
                  <td className="n">{valueText(x.closed)}</td>
                  <td className="n">{valueText(x.current)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      申告に反映するには、次の順に直してください。
      <ol style={{ margin: '4px 0 0', paddingLeft: 22 }}>
        <li>この画面で、締めを解除する</li>
        {hasEntry && isTaxChanged && (
          <li>
            <Link to={`/books/years/${year.year}?tab=adjustments`}>消費税の仕訳</Link>を作り直す
          </li>
        )}
        <li>この画面で、締め直す</li>
        <li>
          <Link to={`/filing/years/${year.year}`}>申告の画面</Link>で、決算を取り込み直す
        </li>
      </ol>
    </div>
  )
}

function Versions() {
  const { year } = useYear()
  const { data, error } = useSnapshots(year.year)
  if (error) return <ErrorNote error={error} />
  if (!data || data.items.length === 0) return null
  return (
    <section aria-label="締めた決算">
      <h2>締めた決算</h2>
      <table>
        <thead>
          <tr>
            <th className="n">版</th>
            <th>締めた日</th>
            <th className="n">控除前の所得</th>
            <th>状態</th>
          </tr>
        </thead>
        <tbody>
          {data.items.map((x) => (
            <tr key={x.id}>
              <td className="n">{x.revision}</td>
              <td>{x.created_at && dateOf(x.created_at)}</td>
              <td className="n">{yen(x.income_before_deductions_amount)}</td>
              <td>
                {x.withdrawn_at === null ? (
                  <span className="tag ok">現在の版</span>
                ) : (
                  <>
                    <span className="tag">取り下げ</span>{' '}
                    <span className="sub">
                      {dateOf(x.withdrawn_at)} に締めを解除
                      {x.withdrawn_reason && `（理由: ${x.withdrawn_reason}）`}
                    </span>
                  </>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}
