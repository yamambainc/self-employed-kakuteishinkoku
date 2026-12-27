import type { Schemas } from '../api/client'
import { useTaxStatus } from '../api/hooks'
import { CATEGORIES } from '../components/entry'
import { ErrorNote } from '../components/ui'
import { yen } from '../format'
import { Registration, SPECIALS, Yen, type Settings } from './SettingsForm'

/** 設定の値では持たない答え。 */
export interface Answers {
  isRegistered: boolean
  hasSimplifiedNotice: boolean
  usesSpecial: boolean
}

export const NO_ANSWERS: Answers = {
  isRegistered: false,
  hasSimplifiedNotice: false,
  usesSpecial: true,
}

/** 答えに合う設定。判定できない間は、免税のままにする。 */
export function answeredSettings(
  value: Settings,
  answers: Answers,
  status: Schemas['TaxStatus'] | undefined,
): Settings {
  const method = status?.consumption_tax_method ?? 'EXEMPT'
  const isTaxable = method !== 'EXEMPT'
  return {
    ...value,
    consumption_tax_method: method,
    taxable_from: status?.taxable_from ?? null,
    consumption_tax_special_code:
      answers.usesSpecial && status?.is_special_available ? status.special_code : null,
    simplified_category: method === 'SIMPLIFIED' ? (value.simplified_category ?? null) : null,
    has_taxable_election: isTaxable && value.has_taxable_election,
    is_exemption_restricted: isTaxable && value.is_exemption_restricted,
    ...(!answers.isRegistered && { invoice_registration_no: null, invoice_registered_on: null }),
  }
}

export const useAnsweredStatus = (year: number, value: Settings, answers: Answers) =>
  useTaxStatus({
    year,
    is_registered: answers.isRegistered,
    has_simplified_notice: answers.hasSimplifiedNotice,
    has_taxable_election: value.has_taxable_election,
    is_exemption_restricted: value.is_exemption_restricted,
    registered_on: (answers.isRegistered && value.invoice_registered_on) || null,
    base_period_sales_amount: value.base_period_sales_amount ?? null,
    specified_period_sales_amount: value.specified_period_sales_amount ?? null,
    specified_period_salary_amount: value.specified_period_salary_amount ?? null,
  })

/** 最初の年分の消費税を、質問に答えて決める。 */
export function TaxQuestions({
  year,
  value,
  answers,
  onChange,
  onAnswer,
}: {
  year: number
  value: Settings
  answers: Answers
  onChange: (value: Settings) => void
  onAnswer: (answers: Answers) => void
}) {
  const { data: status, error } = useAnsweredStatus(year, value, answers)
  const set = (values: Partial<Settings>) => onChange({ ...value, ...values })
  const limit = status?.sales_limit_amount
  const isOver = limit !== undefined && (value.specified_period_sales_amount ?? 0) > limit
  const canChooseNotice = status?.is_taxable === true
  return (
    <section aria-label="消費税の質問">
      <h2>消費税</h2>
      <p className="sub">答えから、免税か課税かと、使える特例が決まります。</p>
      <div className="form wide">
        <YesNo
          question="インボイス（適格請求書）の登録を受けていますか"
          value={answers.isRegistered}
          onChange={(isRegistered) => onAnswer({ ...answers, isRegistered })}
        />
        {answers.isRegistered && <Registration value={value} required onChange={set} />}
        <span className="lb">2 年前（{year - 2} 年）の売上</span>
        <span className="row">
          <Yen
            name={`${year - 2} 年の売上`}
            value={value.base_period_sales_amount}
            onChange={(x) => set({ base_period_sales_amount: x })}
          />
          <span className="sub sm">消費税のかかる売上の合計。事業をしていなければ 0</span>
        </span>
        <span className="lb">前の年（{year - 1} 年）の 1〜6 月の売上</span>
        <span className="row">
          <Yen
            name={`${year - 1} 年の 1〜6 月の売上`}
            value={value.specified_period_sales_amount}
            onChange={(x) => set({ specified_period_sales_amount: x })}
          />
          {limit !== undefined && (
            <span className="sub sm">どちらかの売上が {yen(limit)} 円を超えると、課税事業者</span>
          )}
        </span>
        {isOver && (
          <>
            <span className="lb">前の年の 1〜6 月に払った給与</span>
            <span className="row">
              <Yen
                name={`${year - 1} 年の 1〜6 月に払った給与`}
                value={value.specified_period_salary_amount}
                onChange={(x) => set({ specified_period_salary_amount: x })}
              />
              <span className="sub sm">
                給与が {yen(limit)} 円以下なら、この期間の売上では課税事業者になりません
              </span>
            </span>
          </>
        )}
        {canChooseNotice && (
          <YesNo
            question="簡易課税制度選択届出書を出していますか"
            value={answers.hasSimplifiedNotice}
            onChange={(hasSimplifiedNotice) => onAnswer({ ...answers, hasSimplifiedNotice })}
          />
        )}
        {status?.consumption_tax_method === 'SIMPLIFIED' && (
          <>
            <label htmlFor="question-category">事業区分</label>
            <span>
              <select
                id="question-category"
                className="in"
                value={value.simplified_category ?? ''}
                onChange={(e) => set({ simplified_category: e.target.value || null })}
              >
                <option value="">選んでください</option>
                {CATEGORIES.map(([code, label]) => (
                  <option key={code} value={code}>
                    {label}
                  </option>
                ))}
              </select>
            </span>
          </>
        )}
      </div>
      <details className="fold">
        <summary>当てはまる人だけ：そのほかの届出など</summary>
        <label className="plain">
          <input
            type="checkbox"
            checked={value.has_taxable_election}
            onChange={(e) => set({ has_taxable_election: e.target.checked })}
          />
          課税事業者選択届出書の効力がある
        </label>
        <br />
        <label className="plain">
          <input
            type="checkbox"
            checked={value.is_exemption_restricted}
            onChange={(e) => set({ is_exemption_restricted: e.target.checked })}
          />
          高額な資産を買ったことなどで、免税事業者になれない年
        </label>
      </details>
      <ErrorNote error={error} />
      {status && (
        <Result
          year={year}
          status={status}
          usesSpecial={answers.usesSpecial}
          onSpecial={(usesSpecial) => onAnswer({ ...answers, usesSpecial })}
        />
      )}
    </section>
  )
}

const NAMES = { EXEMPT: '免税', SIMPLIFIED: '簡易課税', STANDARD: '本則課税' }

function Result({
  year,
  status,
  usesSpecial,
  onSpecial,
}: {
  year: number
  status: Schemas['TaxStatus']
  usesSpecial: boolean
  onSpecial: (value: boolean) => void
}) {
  const method = status.consumption_tax_method
  if (method === null)
    return (
      <div className="note wa" role="status">
        過去の売上を入れると、免税か課税かが分かります。入れずに作ると、免税で始めます。
      </div>
    )
  const special = status.special_code
  const missing = status.missing
    .map((x) =>
      x === 'BASE_PERIOD_SALES' ? `${year - 2} 年の売上` : `${year - 1} 年の 1〜6 月の売上`,
    )
    .join('と、')
  // 登録日からになるのは、登録のほかに理由が無いとき
  const isAssumed = missing !== '' && status.taxable_from !== `${year}-01-01`
  return (
    <div className="note in2" role="status">
      {method === 'EXEMPT' ? (
        <>
          <b>免税事業者です。</b>消費税の申告は要りません。
        </>
      ) : (
        <>
          <b>課税事業者です（{NAMES[method]}）。</b>理由：{status.reasons.join('、')}。
          {status.taxable_from} からの取引が対象です。
          {isAssumed && '過去の売上が多ければ、1 月 1 日からになります。'}
          {special && status.is_special_available === null && (
            <div>
              <b>
                {missing}を入れると、{SPECIALS[special] ?? special}を使えるかが分かります。
              </b>
              入れずに作ると、特例を使わない設定で始めます。
            </div>
          )}
          {special && status.is_special_available && (
            <div>
              <label className="plain">
                <input
                  type="checkbox"
                  checked={usesSpecial}
                  onChange={(e) => onSpecial(e.target.checked)}
                />
                {SPECIALS[special] ?? special}を使う
              </label>{' '}
              納付額は「年分の決算」で、ほかの方法と比べられます。後で変えられます。
            </div>
          )}
        </>
      )}
    </div>
  )
}

function YesNo({
  question,
  value,
  onChange,
}: {
  question: string
  value: boolean
  onChange: (value: boolean) => void
}) {
  return (
    <>
      <span className="lb">{question}</span>
      <span className="row" role="radiogroup" aria-label={question}>
        {[false, true].map((x) => (
          <label key={String(x)} className="plain">
            <input
              type="radio"
              name={question}
              checked={value === x}
              onChange={() => onChange(x)}
            />
            {x ? 'はい' : 'いいえ'}
          </label>
        ))}
      </span>
    </>
  )
}
