import { useState } from 'react'
import { Link } from 'react-router'

import { api, unwrap, type Schemas } from '../api/client'
import { useCommand, useConsumptionTax, useInventoryAdjustments, useSnapshots } from '../api/hooks'
import { ConfirmButton } from '../components/Confirm'
import { UsedRule } from '../components/TaxRules'
import { ErrorNote, Loading } from '../components/ui'
import { parseYen, yen } from '../format'
import { useYear } from '../year'
import { Card } from './Adjustments'

const METHODS = { STANDARD: '本則課税', SIMPLIFIED: '簡易課税' }

/** 課税事業者の年分の、消費税の計算と、精算の仕訳。 */
export function ConsumptionTax() {
  const { year } = useYear()
  const { data, error } = useConsumptionTax(year.year)
  const { data: snapshots } = useSnapshots(year.year)
  const difference = snapshots?.consumption_tax_difference
  const s = year.settings
  return (
    <>
      <Card
        kind="consumption-tax"
        title="4. 消費税"
        help={<Link to={`/books/years/${year.year}?tab=settings`}>消費税の設定を確かめる</Link>}
      />
      <ErrorNote error={error} />
      {!data && !error && <Loading />}
      {data?.is_stopped && (
        <div className="note wa">
          消費税の計算を止めています。このツールの外で計算した額を、
          <Link to="/books/journal-entries?new=consumption-tax">精算の仕訳として登録</Link>
          してください。
          {s.tax_accounting === 'EXCLUDED' &&
            '仮受消費税、仮払消費税、仮払金（中間納付）の残高も 0 円にします。'}
        </div>
      )}
      {data?.findings.map((x) => (
        <div key={x} className="note wa">
          {x}。設定を確かめてください。
        </div>
      ))}
      {data?.notices.map((x) => (
        <div key={x} className="note wa">
          {x}。
        </div>
      ))}
      {difference && (
        <div className="note wa">
          {difference.closed_annual_amount !== difference.current_annual_amount
            ? `締めた額（${yen(difference.closed_annual_amount)} 円）と違います。`
            : '税額は締めた額と同じですが、申告書の欄の値が違います。'}
          <Link to={`/books/years/${year.year}?tab=close`}>「締め」の画面で、直し方を見る</Link>
        </div>
      )}
      {data?.totals && <Totals data={data} totals={data.totals} />}
      {s.consumption_tax_method === 'STANDARD' && !s.consumption_tax_special_code && <Inventory />}
    </>
  )
}

function Totals({
  data,
  totals,
}: {
  data: Schemas['ConsumptionTax']
  totals: Schemas['TaxTotals']
}) {
  const rows: [string, number][] = [
    ['課税標準額', totals.base_amount],
    ['売上にかかる消費税（国税）', totals.output_tax_amount],
    ['差し引く税額（国税）', totals.deduction_amount],
    ['消費税（国税）', totals.national_amount],
    ['地方消費税', totals.local_amount],
    ['1 年分の税額', totals.annual_amount],
    ['中間納付', totals.interim_amount],
  ]
  return (
    <>
      <h3>計算の結果</h3>
      <table aria-label="消費税の計算" style={{ maxWidth: 460 }}>
        <tbody>
          {rows.map(([name, amount]) => (
            <tr key={name}>
              <td>{name}</td>
              <td className="n">{yen(amount)}</td>
            </tr>
          ))}
          <tr>
            <th>{totals.balance_amount < 0 ? '還付される額' : '納める額'}</th>
            <th className="n">{yen(Math.abs(totals.balance_amount))}</th>
          </tr>
        </tbody>
      </table>
      <details>
        <summary>計算の根拠</summary>
        <table>
          <tbody>
            {data.steps.map((x, i) => (
              <tr key={i}>
                <td>
                  {x.formula}
                  <div className="sub sm">
                    {Object.entries(x.inputs)
                      .map(([k, v]) => `${k} ${typeof v === 'number' ? yen(v) : v}`)
                      .join('、')}
                  </div>
                </td>
                <td className="n">{yen(x.result)}</td>
                <td className="sm">
                  {x.rules.map((r) => (
                    <UsedRule key={r.code + r.text} rule={r} service="books" />
                  ))}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
      {data.choices.length > 1 && (
        <>
          <h3>方法の比較</h3>
          <table aria-label="方法の比較">
            <thead>
              <tr>
                <th>方法</th>
                <th className="n">1 年分の税額</th>
                <th>選べるか</th>
              </tr>
            </thead>
            <tbody>
              {data.choices.map((x) => (
                <tr key={`${x.method}-${x.is_special}`}>
                  <td>
                    {METHODS[x.method]}
                    {x.is_special && 'の申告書で特例'}{' '}
                    {x.is_current && <span className="tag ok">今の設定</span>}
                  </td>
                  <td className="n">{x.annual_amount !== null && yen(x.annual_amount)}</td>
                  <td>
                    {x.is_available === null
                      ? `${missingSales(data)}の売上が分からず、判定できません。「1 設定」の過去の課税売上高に入れてください`
                      : x.is_available
                        ? '選べます'
                        : '選べません'}
                    {x.reasons.map((r) => (
                      <div key={r} className="sub sm">
                        {r}
                      </div>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </>
  )
}

/** 判定に足りない、過去の売上の期間。 */
const missingSales = (data: Schemas['ConsumptionTax']) =>
  [
    data.base_period_sales_amount === null && '2 年前の 1 年間',
    data.specified_period_sales_amount === null && '前の年の 1〜6 月',
  ]
    .filter(Boolean)
    .join('と、')

const KINDS = {
  OPENING: '課税事業者になった日の前日の在庫',
  CLOSING: '翌年に免税になる年の、年末の在庫',
}
const RATES = {
  STANDARD: '標準税率',
  REDUCED_FOOD: '軽減税率（飲食料品）',
  REDUCED_NEWSPAPER: '軽減税率（新聞）',
}

/** 免税と課税が切り替わるときの、棚卸資産の調整。 */
function Inventory() {
  const { year, isOpen } = useYear()
  const { data = [], error } = useInventoryAdjustments(year.year)
  const [kind, setKind] = useState<keyof typeof KINDS>('OPENING')
  const [rate, setRate] = useState<keyof typeof RATES>('STANDARD')
  const [description, setDescription] = useState('')
  const [cost, setCost] = useState('')
  const [day, setDay] = useState('')
  const [transitional, setTransitional] = useState(false)
  const path = { year: year.year }
  const add = useCommand((body: Schemas['InventoryInput'], key) =>
    unwrap(
      api.POST('/api/books/v1/fiscal-years/{year}/inventory-adjustments', {
        params: { path, header: key },
        body,
      }),
    ),
  )
  const remove = useCommand((item_id: string) =>
    unwrap(
      api.DELETE('/api/books/v1/fiscal-years/{year}/inventory-adjustments/{item_id}', {
        params: { path: { ...path, item_id } },
      }),
    ),
  )
  const amount = parseYen(cost)
  return (
    <details open={data.length > 0}>
      <summary>免税と課税が切り替わるときの、在庫の調整</summary>
      <ErrorNote error={error} />
      {data.length > 0 && (
        <table aria-label="在庫の調整">
          <tbody>
            {data.map((x) => (
              <tr key={x.id}>
                <td>{KINDS[x.kind]}</td>
                <td>{x.description}</td>
                <td>{RATES[x.rate_kind]}</td>
                <td>{x.purchased_on} に仕入れ</td>
                <td className="n">{yen(x.cost_amount)}</td>
                <td>
                  <ConfirmButton
                    label="削除"
                    className="link sm"
                    disabled={!isOpen || remove.isPending}
                    onConfirm={() => remove.mutate(x.id)}
                  >
                    <b>{x.description}</b>
                    <p>
                      {KINDS[x.kind]}　{yen(x.cost_amount)} 円
                    </p>
                  </ConfirmButton>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <form
        className="row"
        style={{ marginTop: 8 }}
        onSubmit={(e) => {
          e.preventDefault()
          if (!amount) return
          add.mutate(
            {
              kind,
              description: description.trim(),
              cost_amount: amount,
              rate_kind: rate,
              purchased_on: day,
              is_transitional: transitional,
            },
            {
              onSuccess: () => {
                setDescription('')
                setCost('')
              },
            },
          )
        }}
      >
        <select
          className="in"
          aria-label="在庫の種類"
          value={kind}
          onChange={(e) => setKind(e.target.value as keyof typeof KINDS)}
        >
          {Object.entries(KINDS).map(([k, label]) => (
            <option key={k} value={k}>
              {label}
            </option>
          ))}
        </select>
        <input
          className="in"
          aria-label="在庫の名前"
          placeholder="在庫の名前"
          required
          maxLength={100}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
        />
        <select
          className="in"
          aria-label="税率"
          value={rate}
          onChange={(e) => setRate(e.target.value as keyof typeof RATES)}
        >
          {Object.entries(RATES).map(([k, label]) => (
            <option key={k} value={k}>
              {label}
            </option>
          ))}
        </select>
        <label className="row">
          仕入れた日
          <input
            type="date"
            className="in"
            required
            value={day}
            onChange={(e) => setDay(e.target.value)}
          />
        </label>
        <label className="row">
          税込の取得費用
          <input
            className="in num"
            style={{ width: 110 }}
            inputMode="numeric"
            required
            value={cost}
            onChange={(e) => setCost(e.target.value)}
          />
        </label>
        <label className="plain">
          <input
            type="checkbox"
            checked={transitional}
            onChange={(e) => setTransitional(e.target.checked)}
          />
          インボイスの無い仕入れ
        </label>
        <button type="submit" className="btn" disabled={!isOpen || !amount || add.isPending}>
          在庫を足す
        </button>
      </form>
      <ErrorNote error={add.error ?? remove.error} />
    </details>
  )
}
