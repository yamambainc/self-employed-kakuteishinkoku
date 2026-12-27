import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import { api, filingApi, unwrap, type Schemas } from '../api/client'
import { yen } from '../format'
import { ErrorNote, Loading } from './ui'

type Service = 'books' | 'filing'
type Rule = Schemas['TaxRule']
type RuleSet = Schemas['TaxRuleSet']

const BASES = {
  TAX_YEAR: '年分',
  TRANSACTION_DATE: '取引日',
  PAYMENT_DATE: '支払日',
  ACQUISITION_DATE: '取得日',
}
const OPEN_END = '9999-12-31'

const useTaxRules = (service: Service) =>
  useQuery({
    queryKey: ['tax-rules', service],
    queryFn: () =>
      service === 'books'
        ? unwrap(api.GET('/api/books/v1/tax-rules'))
        : unwrap(filingApi.GET('/api/filing/v1/tax-rules')),
  })

const useTaxRule = (service: Service, code: string) =>
  useQuery({
    queryKey: ['tax-rule', service, code],
    enabled: code !== '',
    queryFn: () => {
      const params = { path: { code } }
      return service === 'books'
        ? unwrap(api.GET('/api/books/v1/tax-rules/{code}', { params }))
        : unwrap(filingApi.GET('/api/filing/v1/tax-rules/{code}', { params }))
    },
  })

/** 税マスタの種類、適用期間、値、出典。値はツールに入っているもので、画面からは変えない。 */
export function TaxRules({ service, year }: { service: Service; year: number }) {
  const [params, setParams] = useSearchParams()
  const [text, setText] = useState('')
  const { data, error } = useTaxRules(service)
  const items = data?.items.filter((x) => x.name.includes(text.trim())) ?? []
  const wanted = params.get('rule')
  const code = data?.items.find((x) => x.code === wanted)?.code ?? items[0]?.code ?? ''
  const rule = useTaxRule(service, code)
  const select = (next: string) => {
    const values = new URLSearchParams(params)
    values.set('rule', next)
    setParams(values, { replace: true })
  }
  return (
    <>
      <p className="sub">
        {service === 'books' ? '決算' : '申告'}
        の計算に使う、税制で決まる数値です。ツールに入っている値で、画面からは変えられません。
      </p>
      <ErrorNote error={error} />
      {!data && !error && <Loading />}
      <div className="row" style={{ marginBottom: 14 }}>
        <input
          className="in"
          type="search"
          aria-label="種類の検索"
          placeholder="種類の名前"
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      </div>
      {data && (
        <div className="split">
          <div className="l scroll">
            <table aria-label="税マスタの種類">
              <tbody>
                {items.map((x) => (
                  <tr
                    key={x.code}
                    className={`pick-row ${x.code === code ? 'on' : ''}`}
                    aria-current={x.code === code}
                    onClick={() => select(x.code)}
                  >
                    <td>
                      <button type="button" className="row-button" onClick={() => select(x.code)}>
                        {x.name}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {items.length === 0 && <p className="sub">見つかりません。</p>}
          </div>
          <div className="r">
            <ErrorNote error={rule.error} />
            {rule.isLoading && <Loading />}
            {rule.data && <Detail rule={rule.data} year={year} />}
          </div>
        </div>
      )}
    </>
  )
}

const coversYear = (x: RuleSet, year: number): boolean =>
  x.valid_from <= `${year}-12-31` && x.valid_to >= `${year}-01-01`

function Detail({ rule, year }: { rule: Rule; year: number }) {
  // 選んだ年にかかる期間を先に、ほかは新しい順に並べる
  const sets = rule.sets
    .toReversed()
    .toSorted((a, b) => Number(coversYear(b, year)) - Number(coversYear(a, year)))
  return (
    <section aria-label={rule.name}>
      <b className="big">{rule.name}</b>
      {rule.note && <p>{rule.note}</p>}
      <p className="sub sm">
        {BASES[rule.date_basis]}で決まる
        {rule.rounding_text && `　端数は ${rule.rounding_text}`}
      </p>
      {sets.map((x) => (
        <Period key={x.valid_from} found={x} year={year} />
      ))}
    </section>
  )
}

function Period({ found, year }: { found: RuleSet; year: number }) {
  const hasName = found.rows.some((x) => x.name !== '')
  const hasBand = found.rows.some((x) => x.lower_amount > 0 || x.upper_amount !== null)
  const hasValue = found.rows.some((x) => x.text !== '')
  return (
    <>
      <h2>
        {found.valid_from} 〜 {found.valid_to === OPEN_END ? '' : found.valid_to}{' '}
        {coversYear(found, year) && <span className="tag ok">{year} 年にかかる</span>}
      </h2>
      <p className="sm">
        出典{' '}
        <a href={found.source_url} target="_blank" rel="noreferrer">
          {found.source_title}
        </a>
      </p>
      {found.rows.length > 0 && (
        <div className="scroll" style={{ maxHeight: 420 }}>
          <table aria-label={`${found.valid_from} からの値`}>
            <thead>
              <tr>
                {hasName && <th>区分</th>}
                {hasBand && <th>額の範囲</th>}
                {hasValue && <th className="n">値</th>}
              </tr>
            </thead>
            <tbody>
              {found.rows.map((x) => (
                <tr key={`${x.key1} ${x.key2} ${x.lower_amount}`}>
                  {hasName && <td>{x.name}</td>}
                  {hasBand && <td>{band(x)}</td>}
                  {hasValue && <td className="n">{x.text}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}

const band = (x: Schemas['TaxRuleRow']): string =>
  [
    x.lower_amount > 0 && `${yen(x.lower_amount)} 円以上`,
    x.upper_amount !== null && `${yen(x.upper_amount)} 円未満`,
  ]
    .filter(Boolean)
    .join(' ')

/** 計算の根拠に使った、税マスタの値と適用期間、出典。 */
export function UsedRule({ rule, service }: { rule: Schemas['RuleUse']; service: Service }) {
  const page = service === 'books' ? '/books/masters?tab=tax-rules&' : '/filing/tax-rules?'
  return (
    <div className="sm">
      <Link to={`${page}rule=${rule.code}`}>{rule.name}</Link>
      {rule.text && `　${rule.text}`}
      <div className="sub">
        {rule.valid_from} 〜 {rule.valid_to === OPEN_END ? '' : rule.valid_to}{' '}
        <a href={rule.source_url} target="_blank" rel="noreferrer">
          {rule.source_title}
        </a>
      </div>
    </div>
  )
}
