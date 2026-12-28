import { Link } from 'react-router'

import { api, unwrap, type Schemas } from '../api/client'
import {
  useAccounts,
  useAdjustment,
  useCommand,
  useDepreciation,
  type AdjustmentKind,
} from '../api/hooks'
import { ErrorNote, Loading } from '../components/ui'
import { percent, yen } from '../format'
import { useYear } from '../year'
import { Steps } from './Assets'
import { ConsumptionTax } from './ConsumptionTax'

const STATUS = {
  NONE: ['', '対象はありません'],
  MISSING: ['wa', 'まだ登録していません'],
  STALE: ['wa', '計算が変わりました。作り直しが要ります'],
  CURRENT: ['ok', '登録済み'],
} as const

/** 決算の仕訳。計算の内容を確かめてから登録する。 */
export function AdjustmentsTab() {
  const { year } = useYear()
  const { data: tax } = useAdjustment(year.year, 'consumption-tax')
  return (
    <>
      <h2>1. 発生日の修正と、貸倒引当金</h2>
      <p>
        年末までに発生して、まだ払っていない経費（未払金）や、翌年の分の前払いなどを、
        <Link to="/books/journal-entries?new=adjustment">決算の仕訳として登録</Link>
        します。前の年に貸倒引当金を繰り入れていれば、その戻し入れも登録します。
      </p>
      <Card
        kind="depreciation"
        title="2. 減価償却"
        help={<Link to="/books/assets">固定資産を確かめる</Link>}
      />
      <Card
        kind="apportionment"
        title="3. 家事按分"
        help={<Link to="/books/masters?tab=apportionment">按分の割合を確かめる</Link>}
      />
      {year.settings.consumption_tax_method !== 'EXEMPT' ? (
        <ConsumptionTax />
      ) : tax?.registered.length ? (
        // 課税から免税に変えた後に残っている、精算の仕訳を打ち消す
        <Card kind="consumption-tax" title="4. 消費税" help={null} />
      ) : (
        <>
          <h2>4. 消費税</h2>
          <p className="sub">免税の年分なので、消費税の仕訳は要りません。</p>
        </>
      )}
    </>
  )
}

export function Card({
  kind,
  title,
  help,
}: {
  kind: AdjustmentKind
  title: string
  help: React.ReactNode
}) {
  const { year, isOpen } = useYear()
  const { data, error } = useAdjustment(year.year, kind)
  const run = useCommand((expected_input_hash: string, key) =>
    unwrap(
      api.POST('/api/books/v1/fiscal-years/{year}/adjustments/{kind}', {
        params: { path: { year: year.year, kind }, header: key },
        body: { expected_input_hash },
      }),
    ),
  )
  const isPending = data?.status === 'MISSING' || data?.status === 'STALE'
  return (
    <section aria-label={title}>
      <div className="row" style={{ marginTop: 22 }}>
        <h2 style={{ margin: 0 }}>{title}</h2>
        {data && <span className={`tag ${STATUS[data.status][0]}`}>{STATUS[data.status][1]}</span>}
        <span className="grow" />
        <span className="sm">{help}</span>
      </div>
      <ErrorNote error={error} />
      {!data && !error && <Loading />}
      {data?.problems.map((p) => (
        <div key={p.message} className="note bad">
          {p.message}
        </div>
      ))}
      {data && data.entries.length > 0 && <PlannedTable entries={data.entries} />}
      {data && data.shares.length > 0 && <Shares shares={data.shares} />}
      {kind === 'depreciation' && <DepreciationSteps />}
      {data && data.status === 'CURRENT' && data.registered.length > 0 && (
        <p className="sub sm">
          登録した仕訳：
          {data.registered.map((e) => (
            <Link key={e.id} to={`/books/journal-entries?id=${e.id}`}>
              {e.entry_no}{' '}
            </Link>
          ))}
        </p>
      )}
      {data && isPending && data.entries.length === 0 && data.problems.length === 0 && (
        <p className="sub">
          {data.registered.length > 0
            ? '計算の結果、仕訳は要らなくなりました。登録すると、前の仕訳を打ち消します。'
            : '計算した額は 0 円です。登録すると、確かめたことを記録します。'}
        </p>
      )}
      <ErrorNote error={run.error} />
      {data && isPending && data.problems.length === 0 && (
        <div className="row end">
          {!isOpen && (
            <span className="sub">
              {data.registered.length > 0 ? '作り直す' : '登録する'}には、先に
              <Link to={`/books/years/${year.year}?tab=close`}>締めの解除</Link>が要ります。
            </span>
          )}
          <button
            type="button"
            className="btn pri"
            disabled={!isOpen || run.isPending}
            onClick={() => run.mutate(data.input_hash)}
          >
            {data.registered.length > 0 ? '作り直す' : '登録する'}
          </button>
        </div>
      )}
    </section>
  )
}

/** 家事按分の、まとまりごとの額と割合。 */
function Shares({ shares }: { shares: Schemas['PrivateShare'][] }) {
  return (
    <details>
      <summary>計算の根拠</summary>
      <table aria-label="家事按分の根拠">
        <thead>
          <tr>
            <th>科目</th>
            <th className="n">対象の合計</th>
            <th className="n">事業の割合</th>
            <th className="n">除く家事の分</th>
            <th>割合の根拠</th>
          </tr>
        </thead>
        <tbody>
          {shares.map((x, i) => (
            <tr key={i}>
              <td>
                {x.account_name}
                {shares.some((y, j) => j !== i && y.account_name === x.account_name) && (
                  <div className="sub sm">{x.tax_note}</div>
                )}
              </td>
              <td className="n">{yen(x.total_amount)}</td>
              <td className="n">{percent(x)}</td>
              <td className="n">{yen(x.private_amount)}</td>
              <td>{x.basis_note}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="sub sm">事業の分は、1 円未満を切り捨てます。</p>
    </details>
  )
}

/** 資産ごとの、償却の計算の段階。 */
function DepreciationSteps() {
  const { year } = useYear()
  const { data } = useDepreciation(year.year)
  const items = data?.items.filter((x) => x.result.steps.length > 0) ?? []
  if (items.length === 0) return null
  return (
    <details>
      <summary>計算の根拠</summary>
      {items.map((x) => (
        <section key={x.asset.id} aria-label={`${x.asset.name}の根拠`}>
          <h3>{x.asset.name}</h3>
          <Steps steps={x.result.steps} />
        </section>
      ))}
    </details>
  )
}

function PlannedTable({ entries }: { entries: Schemas['PlannedEntry'][] }) {
  const { data: accounts = [] } = useAccounts()
  const name = (code: string) => accounts.find((a) => a.code === code)?.name ?? code
  return (
    <table>
      <thead>
        <tr>
          <th>日付</th>
          <th>摘要</th>
          <th>科目</th>
          <th className="n">借方</th>
          <th className="n">貸方</th>
        </tr>
      </thead>
      <tbody>
        {entries.flatMap((e) =>
          e.lines.map((l, i) => (
            <tr key={`${e.key}-${i}`}>
              <td>{i === 0 && e.entry_date}</td>
              <td>{i === 0 && e.description}</td>
              <td>{name(l.account_code)}</td>
              <td className="n">{l.side === 'DEBIT' && yen(l.amount)}</td>
              <td className="n">{l.side === 'CREDIT' && yen(l.amount)}</td>
            </tr>
          )),
        )}
      </tbody>
    </table>
  )
}
