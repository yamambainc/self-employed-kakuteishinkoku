import { useState } from 'react'
import { Link } from 'react-router'

import type { FilingSchemas } from '../api/client'
import { useCalculation } from '../api/filing-hooks'
import { ErrorNote, Loading } from '../components/ui'
import { yen } from '../format'
import { LOSS_KINDS, useFiling } from './context'
import type { Tab } from './Year'

type Row = FilingSchemas['CalculationRow']

const PREMISES = {
  MET: ['ok', '済'],
  MISSING: ['wa', '未'],
  PREMISE: ['wa', '前提'],
} as const
/** 計算の入力に出る区分の名前。 */
const KEYS: Record<string, string> = {
  E_FILED: '複式簿記',
  SIMPLE: '簡易な記帳',
  SIMPLE_OVER_LIMIT: '簡易な記帳（前々年の収入が上限を超える）',
  NONE: 'なし',
  SUPERIOR: '優良な電子帳簿',
  SEAMLESS: 'デジタルシームレス保存',
  GENERAL: '一般',
  SPECIFIC: '特定扶養親族',
  ELDERLY: '老人',
  ELDERLY_LIVING_TOGETHER: '同居の老親など',
  SINGLE_PARENT: 'ひとり親',
  WIDOW: '寡婦',
  WORKING_STUDENT: '勤労学生',
  DISABLED: '障害者',
  SPECIAL_DISABLED: '特別障害者',
  SPECIAL_DISABLED_LIVING_TOGETHER: '同居の特別障害者',
  ...LOSS_KINDS,
}
/** 決算の帳票に移れる行。 */
const FROM_CLOSING = 'closing.income_before_deductions'

export function CalculationTab({ go }: { go: (tab: Tab) => void }) {
  const { year } = useFiling()
  const { data, error } = useCalculation(year.year)
  const [picked, setPicked] = useState('incomes.blue_special_deduction')
  if (error)
    return (
      <>
        <ErrorNote error={error} />
        <p>
          <button type="button" className="btn" onClick={() => go('inputs')}>
            申告情報へ
          </button>
        </p>
      </>
    )
  if (!data) return <Loading />
  const row = data.rows.find((x) => x.code === picked) ?? data.rows[0]
  return (
    <>
      {data.filing_blocked.map((x) => (
        <div key={x.message} className="note wa">
          {x.message}。書類は、まだ出力できません。
        </div>
      ))}
      {data.confirmations.map((x) => (
        <div key={x.message} className="note wa">
          {x.message}
        </div>
      ))}
      <div className="columns">
        <div>
          <table aria-label="税額の計算">
            <tbody>
              {data.rows.map((x) => (
                <tr
                  key={x.code}
                  className={x.code === row?.code ? 'on' : x.is_detail ? 'detail' : ''}
                  style={x.is_total ? { fontWeight: 700 } : undefined}
                >
                  <td>{x.name}</td>
                  <td className="n">{yen(x.amount)}</td>
                  <td className="n" style={{ width: 70 }}>
                    {x.steps.length > 0 && (
                      <button
                        type="button"
                        className="link"
                        aria-label={`${x.name}の根拠`}
                        onClick={() => setPicked(x.code)}
                      >
                        根拠
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="result" role="status">
            {data.balance_amount < 0 ? '還付される税金' : '納める税金'}
            <b>{yen(Math.abs(data.balance_amount))} 円</b>
          </p>
          {data.losses_carried_forward.length > 0 && (
            <section aria-label="翌年に繰り越す損失">
              <h2>翌年に繰り越す損失</h2>
              <table>
                <tbody>
                  {data.losses_carried_forward.map((x) => (
                    <tr key={`${x.origin_year}${x.kind}`}>
                      <td>
                        {x.origin_year} 年分の{LOSS_KINDS[x.kind]}
                      </td>
                      <td className="n">{yen(x.amount)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          )}
          <div className="row end">
            <button type="button" className="btn pri" onClick={() => go('finalize')}>
              確定と書類へ
            </button>
          </div>
        </div>
        {row && <Basis row={row} conditions={data.blue_deduction_conditions} />}
      </div>
    </>
  )
}

/** 式、入力、税マスタの値と適用期間、出典。 */
function Basis({ row, conditions }: { row: Row; conditions: FilingSchemas['Premise'][] }) {
  const { year } = useFiling()
  return (
    <aside className="box" aria-label="根拠">
      <h2 style={{ marginTop: 0 }}>根拠: {row.name}</h2>
      {row.steps.map((s, i) => (
        <div key={i}>
          <p className="formula">{s.formula}</p>
          <dl className="kv">
            {Object.entries(s.inputs).map(([name, value]) => (
              <Item
                key={name}
                name={name}
                value={typeof value === 'number' ? yen(value) : (KEYS[value] ?? value)}
              />
            ))}
            <Item name="結果" value={<b>{yen(s.result)}</b>} />
            {s.rules.map((r) => (
              <Rule key={r.code + JSON.stringify(r.values)} rule={r} />
            ))}
          </dl>
        </div>
      ))}
      {row.code === FROM_CLOSING && (
        <p>
          <Link to={`/books/reports?tab=income`}>{year.year} 年の損益計算書を開く</Link>
        </p>
      )}
      {row.code === 'incomes.blue_special_deduction' && conditions.length > 0 && (
        <>
          <h2>この額の条件</h2>
          {conditions.map((c) => (
            <p key={c.name}>
              <span className={`tag ${PREMISES[c.status][0]}`}>{PREMISES[c.status][1]}</span>{' '}
              {c.name}
              {c.limit_amount != null && (
                <span className="sub sm">（満たすと、上限が {yen(c.limit_amount)} 円）</span>
              )}
            </p>
          ))}
        </>
      )}
    </aside>
  )
}

function Rule({ rule }: { rule: FilingSchemas['RuleSource'] }) {
  return (
    <>
      <Item
        name="適用期間"
        value={`${rule.valid_from} 〜 ${rule.valid_to.startsWith('9999') ? '' : rule.valid_to}`}
      />
      <Item
        name="出典"
        value={
          <a href={rule.source_url} target="_blank" rel="noreferrer">
            {rule.source_title}
          </a>
        }
      />
    </>
  )
}

function Item({ name, value }: { name: string; value: React.ReactNode }) {
  return (
    <>
      <dt>{name}</dt>
      <dd>{value}</dd>
    </>
  )
}
