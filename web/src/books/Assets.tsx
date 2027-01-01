import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'

import { api, toApiError, unwrap, type Schemas } from '../api/client'
import {
  toAssetEntry,
  useAssetCandidates,
  useAssets,
  useAssetSchedule,
  useCommand,
  useDepreciation,
  useEntry,
  useTreatments,
  useUnregisteredAssets,
} from '../api/hooks'
import { AssetExplanation, ReviewReason } from '../components/AssetReview'
import { fromEntry, toContent } from '../components/entry'
import { ReasonDialog } from '../components/Reason'
import { UsedRule } from '../components/TaxRules'
import { AccountSelect } from '../components/selects'
import { Dialog, ErrorNote, Field, Loading } from '../components/ui'
import { parseRatio, parseYen, percent, yen } from '../format'
import { useYear } from '../year'
import { LedgerFiles } from './Reports'

type Asset = Schemas['FixedAsset']
type AssetInput = Schemas['AssetInput']
type AssetClass = AssetInput['asset_class']
type Treatment = AssetInput['treatment']

const CLASSES: [AssetClass, string][] = [
  ['TOOLS', '工具器具備品'],
  ['VEHICLE', '車両運搬具'],
  ['MACHINERY', '機械装置'],
  ['BUILDING', '建物'],
  ['BUILDING_FIXTURES', '建物附属設備'],
  ['STRUCTURE', '構築物'],
  ['INTANGIBLE', 'ソフトウエアなど、形の無い資産'],
  ['DEFERRED', '開業費'],
]
const TREATMENTS: Record<Treatment, string> = {
  EXPENSE: '全額を経費',
  LUMP_SUM_3Y: '一括償却資産',
  SMALL_ASSET_SPECIAL: '特例で全額',
  STRAIGHT_LINE: '定額法',
  DECLINING_BALANCE: '定率法',
  DEFERRED_EQUAL: '均等償却',
  DEFERRED_OPTIONAL: '任意償却',
}
const NOTES: Partial<Record<Treatment, string>> = {
  LUMP_SUM_3Y: '3 年で 3 分の 1 ずつ経費にします',
  STRAIGHT_LINE: '毎年同じ額を償却します',
  DEFERRED_EQUAL: '60 か月で均等に償却します',
  DEFERRED_OPTIONAL: '年ごとに、償却する額を決めます',
}
const DISPOSALS = { RETIRED: '除却', SOLD: '売却', PRIVATE_USE: '家事への転用' }
const REGULAR: Treatment[] = ['STRAIGHT_LINE', 'DECLINING_BALANCE']

/** 固定資産の科目に計上した仕訳の、台帳への登録。share は、事業の割合の万分率。 */
export const registerLink = (entryId: string, share: number | null): string =>
  `/books/assets?register=${entryId}` + (share === null ? '' : `&share=${share}`)

export function AssetsPage() {
  const { year } = useYear()
  const [params, setParams] = useSearchParams()
  const [form, setForm] = useState<Partial<AssetInput> | null>(null)
  const assets = useAssets()
  const report = useDepreciation(year.year)
  const id = params.get('id')
  // 取引や仕訳を固定資産の科目に計上した直後は、その取得の登録を開く
  const registering = params.get('register')
  const unregistered = useUnregisteredAssets()
  const fresh = unregistered.data?.find((x) => x.entry.id === registering)
  const select = (next: string | null) => setParams(next ? { id: next } : {}, { replace: true })
  const selected = assets.data?.find((a) => a.id === id)
  const results = new Map(report.data?.items.map((x) => [x.asset.id, x.result]))
  const items = (assets.data ?? []).filter((a) => a.acquired_on <= `${year.year}-12-31`)

  const share = Number(params.get('share'))
  const usage = fresh &&
    share > 0 && {
      usages: [
        {
          business_num: share,
          business_den: 10_000,
          valid_from: fresh.entry.entry_date,
          valid_to: '9999-12-31',
        },
      ],
    }
  const initial = form ?? (fresh ? { ...toInitial(fresh), ...usage } : null)
  if (initial) {
    return (
      <>
        <h1>資産を登録</h1>
        <AssetForm
          key={initial.acquisition_entry_id ?? 'new'}
          initial={initial}
          onCancel={() => {
            setForm(null)
            select(null)
          }}
          onDone={(made) => {
            setForm(null)
            select(made.id)
          }}
        />
      </>
    )
  }
  return (
    <>
      <div className="row">
        <h1>固定資産</h1>
        <span className="grow" />
        <LedgerFiles name="fixed-asset-register" />
        <button type="button" className="btn pri" onClick={() => setForm({})}>
          資産を登録
        </button>
      </div>
      <ErrorNote error={assets.error ?? report.error} />
      {(assets.isPending || report.isPending) && <Loading />}
      {assets.data && items.length === 0 && <p className="sub">固定資産はありません。</p>}
      {items.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>名前</th>
              <th>使用開始</th>
              <th className="n">取得価額</th>
              <th>処理</th>
              <th className="n">耐用年数</th>
              <th className="n">{year.year} 年の償却費</th>
              <th className="n">必要経費</th>
              <th className="n">期末の残高</th>
            </tr>
          </thead>
          <tbody>
            {items.map((a) => {
              const result = results.get(a.id)
              return (
                <tr
                  key={a.id}
                  className={`pick-row ${a.id === id ? 'on' : ''}`}
                  aria-current={a.id === id}
                  onClick={() => select(a.id)}
                >
                  <td>
                    <button type="button" className="row-button b" onClick={() => select(a.id)}>
                      {a.name}
                    </button>{' '}
                    {a.disposal && <span className="tag">{DISPOSALS[a.disposal.kind]}済み</span>}
                  </td>
                  <td>{a.service_started_on}</td>
                  <td className="n">{yen(a.acquisition_amount)}</td>
                  <td>{TREATMENTS[a.treatment]}</td>
                  <td className="n">{a.useful_life_years}</td>
                  <td className="n">{result && yen(result.depreciation_amount)}</td>
                  <td className="n">{result && yen(result.expense_amount)}</td>
                  <td className="n">{result && yen(result.closing_book_amount)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      )}
      {report.data?.plan.problems.map((p) => (
        <div key={p.message} className="note wa">
          {p.message}
        </div>
      ))}
      {report.data && ['MISSING', 'STALE'].includes(report.data.plan.status) && (
        <div className="note in2">
          {report.data.plan.status === 'MISSING'
            ? `${year.year} 年分の償却は、まだ仕訳にしていません。`
            : `${year.year} 年分の償却は、計算が変わったので作り直しが要ります。`}{' '}
          <Link to={`/books/years/${year.year}?tab=adjustments`}>決算の仕訳へ</Link>
        </div>
      )}
      {selected && (
        <AssetDetail
          key={selected.id}
          asset={selected}
          result={results.get(selected.id)}
          onClose={() => select(null)}
        />
      )}
      <Unregistered onRegister={setForm} />
      <Candidates />
    </>
  )
}

const toInitial = (x: Schemas['UnregisteredEntry']): Partial<AssetInput> => ({
  name: x.entry.description,
  account_code: x.account_code,
  ...(x.account_code === 'startup_costs' && {
    asset_class: 'DEFERRED',
    treatment: 'DEFERRED_OPTIONAL',
  }),
  acquired_on: x.entry.entry_date,
  service_started_on: x.entry.entry_date,
  acquisition_amount: x.amount,
  acquisition_entry_id: x.entry.id,
})

/** 固定資産の科目に計上したのに、台帳に無い取得。 */
function Unregistered({ onRegister }: { onRegister: (initial: Partial<AssetInput>) => void }) {
  const { data = [], error } = useUnregisteredAssets()
  if (error) return <ErrorNote error={error} />
  if (data.length === 0) return null
  return (
    <>
      <h2>台帳に登録していない取得</h2>
      <table>
        <tbody>
          {data.map((x) => (
            <tr key={x.entry.id + x.account_code}>
              <td style={{ width: 120 }}>{x.entry.entry_date}</td>
              <td>{x.account_name}</td>
              <td>
                <Link to={`/books/journal-entries?id=${x.entry.id}`}>仕訳 {x.entry.entry_no}</Link>
                　{x.entry.description}
              </td>
              <td className="n b">{yen(x.amount)}</td>
              <td className="n" style={{ width: 120 }}>
                <button
                  type="button"
                  className="btn s pri"
                  onClick={() => onRegister(toInitial(x))}
                >
                  登録する
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  )
}

/** 経費にした買い物のうち、固定資産かを確かめていないもの。 */
function Candidates() {
  const { year } = useYear()
  const { data = [], error } = useAssetCandidates(year.year)
  const [chosen, setChosen] = useState<string | null>(null)
  if (error) return <ErrorNote error={error} />
  if (!data[0]) return null
  return (
    <section aria-label="固定資産かもしれない経費">
      <h2>固定資産かもしれない経費</h2>
      <p className="sub">
        <AssetExplanation limit={data[0].limit_amount} />
      </p>
      <table>
        <tbody>
          {data.map((x) => (
            <tr key={x.entry.id + x.account_code}>
              <td style={{ width: 120 }}>{x.entry_date}</td>
              <td>{x.account_name}</td>
              <td>
                <Link to={`/books/journal-entries?id=${x.entry.id}`}>仕訳 {x.entry.entry_no}</Link>
                　{x.description}
                {chosen === x.entry.id && <CandidateReview candidate={x} />}
              </td>
              <td className="n b">{yen(x.amount)}</td>
              <td className="n" style={{ width: 120 }}>
                {chosen !== x.entry.id && (
                  <button type="button" className="btn s" onClick={() => setChosen(x.entry.id)}>
                    確かめる
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}

function CandidateReview({ candidate }: { candidate: Schemas['AssetCandidate'] }) {
  const navigate = useNavigate()
  const { isOpen } = useYear()
  const { data: entry } = useEntry(candidate.entry.id)
  const path = { entry_id: candidate.entry.id }
  const review = useCommand((reason: string, key) =>
    unwrap(
      api.POST('/api/books/v1/journal-entries/{entry_id}/asset-review', {
        params: { path, header: key },
        body: { reason },
      }),
    ),
  )
  const correct = useCommand(async (before: Schemas['EntryContent'], key) => {
    const asset = await toAssetEntry(before, [candidate.account_code])
    const lines = before.lines.map((l, i) => ({ ...l, ...asset.lines[i] }))
    const made = await unwrap(
      api.POST('/api/books/v1/journal-entries/{entry_id}/correct', {
        params: { path, header: key },
        body: { reason: '固定資産として登録するため', entry: { ...before, lines } },
      }),
    )
    return registerLink(made.entry.id, asset.business_share)
  })
  const toAsset = () => {
    if (!entry) return
    correct.mutate(toContent(fromEntry(entry, [])), { onSuccess: (link) => void navigate(link) })
  }
  return (
    <div className="note wa">
      <button
        type="button"
        className="btn s pri"
        disabled={!isOpen || !entry || correct.isPending}
        onClick={toAsset}
      >
        固定資産として登録する
      </button>
      <div className="sub sm">
        仕訳の科目を「工具器具備品」に訂正し、固定資産の登録に進みます。車などの別の科目にするときは、仕訳帳で訂正してください。
      </div>
      <ReviewReason
        limit={candidate.limit_amount}
        pending={!isOpen || review.isPending}
        onSubmit={(x) => review.mutate(x)}
      />
      <ErrorNote error={correct.error ?? review.error} />
    </div>
  )
}

function AssetDetail({
  asset: a,
  result,
  onClose,
}: {
  asset: Asset
  result: Schemas['YearDepreciation'] | undefined
  onClose: () => void
}) {
  const [mode, setMode] = useState<'edit' | 'dispose' | 'void' | 'undispose' | null>(null)
  if (mode === 'edit') {
    return (
      <section className="box" style={{ marginTop: 20 }} aria-label="固定資産の変更">
        <AssetForm
          asset={a}
          initial={a}
          onCancel={() => setMode(null)}
          onDone={() => setMode(null)}
        />
      </section>
    )
  }
  return (
    <section className="box" style={{ marginTop: 20 }} aria-label={a.name}>
      <div className="row">
        <b className="big">{a.name}</b>
        <span className="grow" />
        <button type="button" className="link sm" onClick={onClose}>
          閉じる
        </button>
      </div>
      <dl className="kv" style={{ marginTop: 10 }}>
        <dt>取得日</dt>
        <dd>
          {a.acquired_on}　数量 {a.quantity}　{a.account_name}
        </dd>
        <dt>事業で使う割合</dt>
        <dd>
          {a.usages.map((u) => (
            <div key={u.valid_from}>
              {percent(u)}
              {a.usages.length > 1 && `　${u.valid_from} から`}
            </div>
          ))}
        </dd>
        {a.useful_life_years && (
          <>
            <dt>耐用年数</dt>
            <dd>
              {a.useful_life_years} 年　{a.useful_life_note}
            </dd>
          </>
        )}
        {a.is_converted && (
          <>
            <dt>転用までの減価</dt>
            <dd>{yen(a.private_use_reduction_amount)} 円</dd>
          </>
        )}
        <dt>取得の仕訳</dt>
        <dd>
          {a.acquisition_entry ? (
            <Link to={`/books/journal-entries?id=${a.acquisition_entry.id}`}>
              仕訳 {a.acquisition_entry.entry_no}
            </Link>
          ) : a.opening_year ? (
            `${a.opening_year} 年の期首から引き継ぎ（未償却残高 ${yen(a.opening_book_amount ?? 0)} 円）`
          ) : (
            <span className="err">結び付いていません</span>
          )}
        </dd>
        {a.disposal && (
          <>
            <dt>{DISPOSALS[a.disposal.kind]}</dt>
            <dd>
              {a.disposal.disposed_on}
              {a.disposal.proceeds_amount > 0 && `　${yen(a.disposal.proceeds_amount)} 円`}　
              {a.disposal.entries.map((e) => (
                <Link key={e.id} to={`/books/journal-entries?id=${e.id}`}>
                  仕訳 {e.entry_no}{' '}
                </Link>
              ))}
            </dd>
          </>
        )}
      </dl>
      {a.history.length > 0 && (
        <>
          <h2>計上した償却</h2>
          <YearTable years={a.history} withEntry />
        </>
      )}
      {result && result.steps.length > 0 && (
        <details style={{ marginTop: 10 }}>
          <summary>{result.year} 年分の計算の根拠</summary>
          <Steps steps={result.steps} />
        </details>
      )}
      <div className="row end" style={{ marginTop: 14 }}>
        {a.disposal ? (
          <button type="button" className="btn" onClick={() => setMode('undispose')}>
            {DISPOSALS[a.disposal.kind]}を取り消す
          </button>
        ) : (
          <>
            <button
              type="button"
              className="btn"
              disabled={a.is_fixed}
              onClick={() => setMode('void')}
            >
              登録を取り消す
            </button>
            {a.asset_class !== 'DEFERRED' && (
              <button type="button" className="btn" onClick={() => setMode('dispose')}>
                除却、売却、転用
              </button>
            )}
          </>
        )}
        <button type="button" className="btn" onClick={() => setMode('edit')}>
          変更する
        </button>
      </div>
      {mode === 'dispose' && <DisposalDialog asset={a} onClose={() => setMode(null)} />}
      {mode === 'void' && (
        <VoidDialog
          asset={a}
          kind="asset"
          title="登録を取り消す"
          text="台帳から除き、締めていない年分の償却の仕訳を打ち消します。取得の仕訳は残ります。"
          onClose={() => setMode(null)}
        />
      )}
      {mode === 'undispose' && (
        <VoidDialog
          asset={a}
          kind="disposal"
          title="除却や売却を取り消す"
          text="作った仕訳と、その年の償却を打ち消し、使用中に戻します。"
          onClose={() => setMode(null)}
        />
      )}
    </section>
  )
}

/** 計算の段階ごとの、式、入力、根拠。 */
export function Steps({ steps }: { steps: Schemas['CalculationStep'][] }) {
  return (
    <table>
      <tbody>
        {steps.map((s, i) => (
          <tr key={i}>
            <td>{s.formula}</td>
            <td className="sub sm">
              {Object.entries(s.inputs)
                .map(([k, v]) => `${k} ${typeof v === 'number' ? yen(v) : v}`)
                .join('、')}
              {s.rules.map((x) => (
                <UsedRule key={x.code + x.text} rule={x} service="books" />
              ))}
            </td>
            <td className="n b">{yen(s.result)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function YearTable({
  years,
  withEntry = false,
}: {
  years: Schemas['YearDepreciation'][]
  withEntry?: boolean
}) {
  return (
    <table style={{ maxWidth: 760 }}>
      <thead>
        <tr>
          <th>年分</th>
          <th className="n">償却費</th>
          <th className="n">必要経費</th>
          <th className="n">期末の残高</th>
          {withEntry && <th className="n">仕訳</th>}
        </tr>
      </thead>
      <tbody>
        {years.map((y) => (
          <tr key={y.year}>
            <td>
              {y.year}
              {y.months < 12 && `（${y.months} か月）`}
            </td>
            <td className="n">{yen(y.depreciation_amount)}</td>
            <td className="n">
              {yen(y.expense_amount)}
              {y.business_num !== y.business_den && (
                <span className="sub sm">（{percent(y)}）</span>
              )}
            </td>
            <td className="n">{yen(y.closing_book_amount)}</td>
            {withEntry && (
              <td className="n">
                {y.entry && (
                  <Link to={`/books/journal-entries?id=${y.entry.id}`}>{y.entry.entry_no}</Link>
                )}
              </td>
            )}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

interface UsageDraft {
  key: string
  ratio: string
  from: string
}

function AssetForm({
  asset,
  initial,
  onDone,
  onCancel,
}: {
  asset?: Asset
  initial: Partial<AssetInput>
  onDone: (asset: Asset) => void
  onCancel: () => void
}) {
  const { year, firstYear } = useYear()
  const [name, setName] = useState(initial.name ?? '')
  const [quantity, setQuantity] = useState(String(initial.quantity ?? 1))
  const [account, setAccount] = useState(initial.account_code ?? 'tools')
  const [kind, setKind] = useState<AssetClass>(initial.asset_class ?? 'TOOLS')
  const [acquired, setAcquired] = useState(initial.acquired_on ?? '')
  const [started, setStarted] = useState(initial.service_started_on ?? '')
  const [cost, setCost] = useState(
    initial.acquisition_amount ? yen(initial.acquisition_amount) : '',
  )
  const [treatment, setTreatment] = useState<Treatment | ''>(initial.treatment ?? '')
  const [life, setLife] = useState(String(initial.useful_life_years ?? ''))
  const [note, setNote] = useState(initial.useful_life_note ?? '')
  const [rental, setRental] = useState(initial.is_rental ?? false)
  const [short, setShort] = useState(initial.is_short_lived ?? false)
  const [converted, setConverted] = useState(initial.is_converted ?? false)
  const [opening, setOpening] = useState(
    initial.opening_book_amount == null ? '' : yen(initial.opening_book_amount),
  )
  const [revised, setRevised] = useState(
    initial.opening_revised_cost_amount == null ? '' : yen(initial.opening_revised_cost_amount),
  )
  const [usages, setUsages] = useState<UsageDraft[]>(() =>
    (initial.usages?.length
      ? initial.usages.map((u) => ({ ratio: percent(u), from: u.valid_from }))
      : [{ ratio: '100%', from: '' }]
    ).map((u) => ({ ...u, key: crypto.randomUUID() })),
  )
  const [optional, setOptional] = useState(() => {
    const found = initial.optional_amounts?.find((x) => x.year === year.year)
    return found ? yen(found.amount) : ''
  })

  const amount = parseYen(cost)
  // 帳簿の開始より前から使っている資産は、どの年分を開いていても、最初の年分の期首の残高を引き継ぐ
  const isOpening = started !== '' && started < `${firstYear}-01-01`
  const isDeferred = kind === 'DEFERRED'
  const isRegular = REGULAR.includes(treatment as Treatment)
  const known = acquired !== '' && started !== '' && amount !== null && amount > 0
  const options = useTreatments(
    {
      asset_class: kind,
      acquired_on: acquired,
      service_started_on: started,
      acquisition_amount: amount ?? 1,
      is_rental: rental,
      is_short_lived: short,
      ...(asset && { asset_id: asset.id }),
    },
    known && acquired <= started,
  )
  const ratios = usages.map((u, i) => ({
    ...parseRatio(u.ratio),
    valid_from: i === 0 ? started : u.from,
    valid_to: '9999-12-31',
  }))
  const isUsageReady = ratios.every(
    (u, i) =>
      u.business_den !== undefined &&
      u.valid_from !== '' &&
      u.valid_from > (ratios[i - 1]?.valid_from ?? ''),
  )
  const others = (initial.optional_amounts ?? []).filter((x) => x.year !== year.year)
  const chosenAmount = parseYen(optional)
  const ready =
    name.trim() !== '' &&
    known &&
    treatment !== '' &&
    isUsageReady &&
    (!isRegular || life !== '') &&
    (!isOpening || parseYen(opening) !== null)
  const body: AssetInput = {
    name: name.trim(),
    quantity: Number(quantity) || 1,
    account_code: account,
    asset_class: kind,
    acquired_on: acquired,
    service_started_on: started,
    acquisition_amount: amount ?? 0,
    treatment: treatment || 'STRAIGHT_LINE',
    useful_life_years: isRegular ? Number(life) || null : null,
    useful_life_note: note.trim() || null,
    is_rental: rental,
    is_short_lived: short,
    // 期首から引き継ぐ資産と開業費では欄を出さないので、前に選んだ値も送らない
    is_converted: converted && !isOpening && !isDeferred,
    acquisition_entry_id: initial.acquisition_entry_id ?? null,
    opening_year: isOpening ? firstYear : null,
    opening_book_amount: isOpening ? parseYen(opening) : null,
    opening_revised_cost_amount:
      isOpening && treatment === 'DECLINING_BALANCE' ? parseYen(revised) : null,
    usages: ratios.map((u, i) => ({
      business_num: u.business_num ?? 0,
      business_den: u.business_den ?? 1,
      valid_from: u.valid_from,
      valid_to: ratios[i + 1] ? dayBefore(ratios[i + 1]?.valid_from ?? '') : '9999-12-31',
    })),
    optional_amounts:
      isDeferred && chosenAmount !== null
        ? [...others, { year: year.year, amount: chosenAmount }]
        : others,
  }
  // 変更するときの予定は、登録し直した場合の計算で示す
  const schedule = useAssetSchedule(
    { ...body, ...(asset && { acquisition_entry_id: null }) },
    ready && !asset,
  )
  const save = useCommand((input: AssetInput, key) =>
    asset
      ? unwrap(
          api.PUT('/api/books/v1/fixed-assets/{asset_id}', {
            params: { path: { asset_id: asset.id } },
            body: input,
          }),
        )
      : unwrap(api.POST('/api/books/v1/fixed-assets', { params: { header: key }, body: input })),
  )
  const error = save.error ?? schedule.error
  const at = (pointer: string) => (error ? toApiError(error).at(pointer) : undefined)
  const isBasisFixed = asset ? asset.is_fixed || asset.disposal !== null : false
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        if (ready) save.mutate(body, { onSuccess: onDone })
      }}
    >
      {isBasisFixed && (
        <div className="note wa">
          締めた年分で償却したか、除却や売却をした資産です。名前と、これからの事業で使う割合だけを変えられます。
        </div>
      )}
      <div className="form two">
        <label htmlFor="asset-name">名前</label>
        <input
          id="asset-name"
          className="in"
          required
          maxLength={100}
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <label htmlFor="asset-quantity">数量</label>
        <span>
          <input
            id="asset-quantity"
            className="in num"
            style={{ width: 80 }}
            inputMode="numeric"
            value={quantity}
            onChange={(e) => setQuantity(e.target.value.replace(/\D/g, ''))}
          />
        </span>
        <label htmlFor="asset-class">種類</label>
        <span>
          <select
            id="asset-class"
            className="in"
            disabled={isBasisFixed}
            value={kind}
            onChange={(e) => {
              setKind(e.target.value as AssetClass)
              setTreatment('')
            }}
          >
            {CLASSES.map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
          </select>
        </span>
        <span className="lb">科目</span>
        <span>
          <AccountSelect
            label="科目"
            categories={['ASSET']}
            value={account}
            disabled={isBasisFixed}
            invalid={at('/account_code') !== undefined}
            onChange={(value) => value && setAccount(value)}
          />
        </span>
        <label htmlFor="asset-acquired">取得日</label>
        <span>
          <input
            id="asset-acquired"
            type="date"
            className="in"
            required
            disabled={isBasisFixed}
            value={acquired}
            onChange={(e) => {
              setAcquired(e.target.value)
              if (started === '' || started === acquired) setStarted(e.target.value)
            }}
          />
        </span>
        <label htmlFor="asset-started">使用開始日</label>
        <span>
          <input
            id="asset-started"
            type="date"
            className="in"
            required
            disabled={isBasisFixed}
            value={started}
            onChange={(e) => setStarted(e.target.value)}
          />
        </span>
        <label htmlFor="asset-cost">取得価額</label>
        <span>
          <input
            id="asset-cost"
            className="in num"
            style={{ width: 150 }}
            inputMode="numeric"
            required
            disabled={isBasisFixed}
            value={cost}
            onChange={(e) => setCost(e.target.value)}
            onBlur={() => amount !== null && setCost(yen(amount))}
          />
        </span>
        <label htmlFor="asset-ratio">事業で使う割合</label>
        <span>
          {usages.map((u, i) => (
            <span key={u.key} className="row" style={{ marginBottom: 4 }}>
              <input
                id={i === 0 ? 'asset-ratio' : undefined}
                aria-label={i === 0 ? undefined : `${i + 1} 番目の割合`}
                className="in num"
                style={{ width: 80 }}
                value={u.ratio}
                onChange={(e) =>
                  setUsages(usages.map((x) => (x === u ? { ...x, ratio: e.target.value } : x)))
                }
              />
              {i > 0 && (
                <>
                  <input
                    type="date"
                    className="in"
                    aria-label={`${i + 1} 番目の割合の始まり`}
                    value={u.from}
                    onChange={(e) =>
                      setUsages(usages.map((x) => (x === u ? { ...x, from: e.target.value } : x)))
                    }
                  />
                  <span className="sub sm">から</span>
                  <button
                    type="button"
                    className="link sm"
                    onClick={() => setUsages(usages.filter((x) => x !== u))}
                  >
                    消す
                  </button>
                </>
              )}
              {i === usages.length - 1 && (
                <button
                  type="button"
                  className="link sm"
                  onClick={() =>
                    setUsages([...usages, { key: crypto.randomUUID(), ratio: u.ratio, from: '' }])
                  }
                >
                  途中で変わる
                </button>
              )}
            </span>
          ))}
        </span>
        {isOpening && (
          <>
            <label htmlFor="asset-opening">{firstYear} 年の期首の未償却残高</label>
            <span>
              <input
                id="asset-opening"
                className="in num"
                style={{ width: 150 }}
                inputMode="numeric"
                required
                disabled={isBasisFixed}
                value={opening}
                onChange={(e) => setOpening(e.target.value)}
              />
              <span className="sub sm" style={{ display: 'block' }}>
                帳簿の開始より前から使っている資産です。{firstYear - 1}{' '}
                年の決算書の、未償却残高を入れます。
              </span>
            </span>
          </>
        )}
        {isOpening && treatment === 'DECLINING_BALANCE' && (
          <>
            <label htmlFor="asset-revised">改定取得価額</label>
            <span>
              <input
                id="asset-revised"
                className="in num"
                style={{ width: 150 }}
                inputMode="numeric"
                disabled={isBasisFixed}
                value={revised}
                onChange={(e) => setRevised(e.target.value)}
              />
              <span className="sub sm" style={{ display: 'block' }}>
                {firstYear - 1} 年に改定償却率を使っていたときだけ入れます。
              </span>
            </span>
          </>
        )}
      </div>
      {!isDeferred && (
        <div className="row" style={{ marginTop: 12 }}>
          {!isOpening && (
            <label className="plain">
              <input
                type="checkbox"
                checked={converted}
                disabled={asset !== undefined || Boolean(initial.acquisition_entry_id)}
                onChange={(e) => setConverted(e.target.checked)}
              />
              家で使っていたものを、事業で使い始めた
            </label>
          )}
          <label className="plain">
            <input
              type="checkbox"
              checked={short}
              disabled={isBasisFixed}
              onChange={(e) => setShort(e.target.checked)}
            />
            使える期間が 1 年未満
          </label>
          <label className="plain">
            <input
              type="checkbox"
              checked={rental}
              disabled={isBasisFixed}
              onChange={(e) => setRental(e.target.checked)}
            />
            人に貸すための資産（貸付けが主な業務のときを除く）
          </label>
        </div>
      )}
      <h2>処理</h2>
      {!known && <p className="sub">取得日と取得価額を入れると、選べる処理を示します。</p>}
      <ErrorNote error={options.error} />
      <fieldset className="plain" disabled={isBasisFixed}>
        {known &&
          options.data?.items.map((o) => (
            <label key={o.treatment} className={`pick ${o.is_available || isOpening ? '' : 'off'}`}>
              <input
                type="radio"
                name="treatment"
                disabled={!o.is_available && !isOpening}
                checked={treatment === o.treatment}
                onChange={() => setTreatment(o.treatment)}
              />
              <b>{o.name}</b>
              <span className="sub sm">{o.note ?? NOTES[o.treatment]}</span>
              {o.treatment === 'SMALL_ASSET_SPECIAL' && (
                <span className="sub sm">
                  ほかの資産の合計 {yen(options.data.special_used_amount)} 円 / 限度額{' '}
                  {yen(options.data.special_limit_amount)} 円
                </span>
              )}
              {treatment === o.treatment && isRegular && (
                <>
                  <span className="lb">耐用年数</span>
                  <input
                    className="in num"
                    style={{ width: 60 }}
                    inputMode="numeric"
                    aria-label="耐用年数"
                    value={life}
                    onChange={(e) => setLife(e.target.value.replace(/\D/g, ''))}
                  />
                  <span className="lb">根拠</span>
                  <input
                    className="in"
                    style={{ flex: 1 }}
                    aria-label="耐用年数の根拠"
                    placeholder="事務机（主に金属製）など"
                    maxLength={400}
                    value={note}
                    onChange={(e) => setNote(e.target.value)}
                  />
                </>
              )}
            </label>
          ))}
      </fieldset>
      {isDeferred && treatment === 'DEFERRED_OPTIONAL' && (
        <label className="row" style={{ marginTop: 8 }}>
          {year.year} 年に償却する額
          <input
            className="in num"
            style={{ width: 150 }}
            inputMode="numeric"
            placeholder="0"
            value={optional}
            onChange={(e) => setOptional(e.target.value)}
          />
        </label>
      )}
      {ready && schedule.data && (
        <>
          <h2>償却の予定</h2>
          {schedule.data.asset.private_use_reduction_amount > 0 && (
            <p className="sub">
              家で使っていた間の減価 {yen(schedule.data.asset.private_use_reduction_amount)}{' '}
              円を引いた額から償却します。
            </p>
          )}
          {schedule.data.years.length > 0 ? (
            <YearTable years={schedule.data.years.slice(0, 10)} />
          ) : (
            <p className="sub">償却はありません。</p>
          )}
          {schedule.data.years.length > 10 && (
            <p className="sub sm">
              {schedule.data.years.at(-1)?.year} 年まで、同じように続きます。
            </p>
          )}
        </>
      )}
      <ErrorNote error={save.error ?? schedule.error} />
      <div className="row end actions">
        <button type="button" className="btn" onClick={onCancel}>
          やめる
        </button>
        <button type="submit" className="btn pri" disabled={!ready || save.isPending}>
          {asset ? '変更する' : '登録する'}
        </button>
      </div>
    </form>
  )
}

function dayBefore(day: string): string {
  if (!day) return '9999-12-31'
  const date = new Date(`${day}T00:00:00Z`)
  date.setUTCDate(date.getUTCDate() - 1)
  return date.toISOString().slice(0, 10)
}

function DisposalDialog({ asset, onClose }: { asset: Asset; onClose: () => void }) {
  const [kind, setKind] = useState<Schemas['DisposalInput']['kind']>('RETIRED')
  const [day, setDay] = useState('')
  const [proceeds, setProceeds] = useState('')
  const [insurance, setInsurance] = useState('')
  const [expense, setExpense] = useState('')
  const { year } = useYear()
  // 消費税では、家事に転用した時の時価で譲渡したものとみなす
  const needsValue = kind === 'PRIVATE_USE' && year.settings.consumption_tax_method !== 'EXEMPT'
  const [account, setAccount] = useState('ordinary_deposit')
  const received = parseYen(proceeds) ?? 0
  const paid = parseYen(expense) ?? 0
  const recovered = parseYen(insurance) ?? 0
  const run = useCommand((body: Schemas['DisposalInput'], key) =>
    unwrap(
      api.POST('/api/books/v1/fixed-assets/{asset_id}/disposal', {
        params: { path: { asset_id: asset.id }, header: key },
        body,
      }),
    ),
  )
  const isBusiness = asset.treatment === 'EXPENSE' || asset.treatment === 'LUMP_SUM_3Y'
  return (
    <Dialog title={`${asset.name}を手放す`} onClose={onClose}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          run.mutate(
            {
              kind,
              disposed_on: day,
              proceeds_amount: kind === 'PRIVATE_USE' && !needsValue ? 0 : received,
              insurance_amount: kind === 'RETIRED' ? recovered : 0,
              expense_amount: kind === 'SOLD' ? paid : 0,
              cash_account_code:
                kind !== 'PRIVATE_USE' && (received || paid || recovered) ? account : null,
              tax_category_code: 'sale_taxable_standard',
            },
            { onSuccess: onClose },
          )
        }}
      >
        <div className="row" role="radiogroup" aria-label="手放し方">
          {(['RETIRED', 'SOLD', 'PRIVATE_USE'] as const).map((k) => (
            <label key={k} className="plain">
              <input
                type="radio"
                name="disposal"
                checked={kind === k}
                onChange={() => setKind(k)}
              />
              {DISPOSALS[k]}
            </label>
          ))}
        </div>
        <Field label="日付">
          <input
            type="date"
            className="in"
            required
            min={asset.service_started_on}
            value={day}
            onChange={(e) => setDay(e.target.value)}
          />
        </Field>
        {(kind !== 'PRIVATE_USE' || needsValue) && (
          <Field
            label={
              kind === 'SOLD'
                ? '売却の額'
                : kind === 'RETIRED'
                  ? '廃材を売った額（無ければ空）'
                  : '転用した時の時価'
            }
          >
            <input
              className="in num"
              inputMode="numeric"
              required={kind !== 'RETIRED'}
              value={proceeds}
              onChange={(e) => setProceeds(e.target.value)}
            />
          </Field>
        )}
        {kind === 'RETIRED' && (
          <Field label="受け取った保険金（無ければ空）">
            <input
              className="in num"
              inputMode="numeric"
              value={insurance}
              onChange={(e) => setInsurance(e.target.value)}
            />
          </Field>
        )}
        {kind === 'SOLD' && (
          <Field label="売却にかかった費用（無ければ空）">
            <input
              className="in num"
              inputMode="numeric"
              value={expense}
              onChange={(e) => setExpense(e.target.value)}
            />
          </Field>
        )}
        {kind !== 'PRIVATE_USE' && (
          <Field label="代金を受け取った科目">
            <AccountSelect
              label="代金を受け取った科目"
              categories={['ASSET', 'LIABILITY', 'EQUITY']}
              value={account}
              onChange={(value) => value && setAccount(value)}
            />
          </Field>
        )}
        <p className="sub sm">
          {kind === 'SOLD'
            ? isBusiness
              ? '売却の額は、事業の収入（雑収入）になります。仕事の性質上、基本的に重要な資産なら譲渡所得になるので、仕訳を手で登録してください。'
              : '売却の利益は、事業所得ではなく譲渡所得になります。帳簿では、事業主借と事業主貸で記帳します。'
            : kind === 'RETIRED'
              ? '残っている帳簿価額のうち、事業の分を除却損として経費にします。'
              : '残っている帳簿価額を、事業主貸に移します。'}
          この日までの償却も、あわせて計上します。
        </p>
        <ErrorNote error={run.error} />
        <div className="row end" style={{ marginTop: 14 }}>
          <button type="button" className="btn" onClick={onClose}>
            やめる
          </button>
          <button type="submit" className="btn pri" disabled={!day || run.isPending}>
            登録する
          </button>
        </div>
      </form>
    </Dialog>
  )
}

function VoidDialog({
  asset,
  kind,
  title,
  text,
  onClose,
}: {
  asset: Asset
  kind: 'asset' | 'disposal'
  title: string
  text: string
  onClose: () => void
}) {
  const run = useCommand((reason: string, key) => {
    const request = {
      params: { path: { asset_id: asset.id }, header: key },
      body: { reason },
    }
    return unwrap(
      kind === 'asset'
        ? api.POST('/api/books/v1/fixed-assets/{asset_id}/void', request)
        : api.POST('/api/books/v1/fixed-assets/{asset_id}/disposal/void', request),
    )
  })
  return (
    <ReasonDialog
      title={title}
      text={text}
      pending={run.isPending}
      error={run.error}
      onClose={onClose}
      onSubmit={(reason) => run.mutate(reason, { onSuccess: onClose })}
    />
  )
}
