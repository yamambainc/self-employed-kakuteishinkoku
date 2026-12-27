import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import { api, unwrap, type Schemas } from '../api/client'
import {
  useAccounts,
  useCommand,
  useConfirmations,
  useOpening,
  useSettingsCheck,
  useYears,
} from '../api/hooks'
import { AccountSelect } from '../components/selects'
import { ErrorNote, Loading, Tabs } from '../components/ui'
import { parseYen, yen } from '../format'
import { useYear } from '../year'
import { AdjustmentsTab } from './Adjustments'
import { CloseTab } from './Closing'
import { ConfirmationList } from './Confirmations'
import { DetailsTab } from './Details'
import { sameSettings, SettingsFields } from './SettingsForm'

type Tab = 'settings' | 'opening' | 'adjustments' | 'details' | 'close'

export function YearPage() {
  const { year } = useYear()
  const [params, setParams] = useSearchParams()
  const items: [Tab, string][] = [
    ...(year.is_first ? ([['opening', '期首残高']] as [Tab, string][]) : []),
    ['settings', '1 設定'],
    ['adjustments', '2 決算の仕訳'],
    ['details', '3 内訳'],
    ['close', '4 締め'],
  ]
  const tab = items.find(([key]) => key === params.get('tab'))?.[0] ?? 'settings'
  const isClosed = year.state === 'CLOSED'
  return (
    <>
      <h1>{year.year} 年分の決算</h1>
      <Tabs value={tab} onChange={(next) => setParams({ tab: next })} items={items} />
      {isClosed && tab !== 'close' && (
        <div className="note in2">
          締めた年分です。直すときは、「4 締め」で締めを解除してください。
        </div>
      )}
      {tab === 'settings' && <SettingsTab />}
      {tab === 'opening' && <OpeningTab />}
      {tab === 'adjustments' && <AdjustmentsTab />}
      {tab === 'details' && <DetailsTab />}
      {tab === 'close' && <CloseTab />}
    </>
  )
}

function SettingsTab() {
  const { year, isOpen, setYear } = useYear()
  const { data } = useYears()
  const [settings, setSettings] = useState(year.settings)
  const { data: questions } = useConfirmations(year.year)
  // 写した設定の確認に答えるまで、前の年分と同じ項目に印を付ける
  const isCopied = questions?.some((x) => x.code === 'COPIED_SETTINGS' && x.answer === null)
  const previous = data?.items.find((y) => y.year === year.year - 1)?.settings
  const copied = isCopied && previous ? sameSettings(previous, year.settings) : []
  const save = useCommand((input: Schemas['Settings']) =>
    unwrap(
      api.PUT('/api/books/v1/fiscal-years/{year}/settings', {
        params: { path: { year: year.year } },
        body: input,
      }),
    ),
  )
  const create = useCommand((input: Schemas['YearInput'], key) =>
    unwrap(api.POST('/api/books/v1/fiscal-years', { params: { header: key }, body: input })),
  )
  const last = data?.items.at(-1)?.year ?? year.year
  return (
    <>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate(settings)
        }}
      >
        <fieldset disabled={!isOpen} style={{ border: 0, padding: 0, margin: 0 }}>
          <div className="form">
            <span className="lb">帳簿の開始日</span>
            <span>{year.book_start_date}</span>
            <SettingsFields
              value={settings}
              year={year.year}
              copied={copied}
              onChange={setSettings}
            />
          </div>
          <ErrorNote error={save.error} />
          {save.isSuccess && (
            <div className="note in2" role="status">
              保存しました。登録済みの仕訳は変わりません。次は「2 決算の仕訳」です。
            </div>
          )}
          <div className="row end" style={{ marginTop: 16 }}>
            <button type="submit" className="btn pri" disabled={save.isPending}>
              設定を保存する
            </button>
          </div>
        </fieldset>
      </form>
      <Problems />
      <ConfirmationList />
      <ClosedBusiness />
      <h2>次の年分</h2>
      <div className="row">
        <span className="sub">{last} 年分の設定を写して作ります。</span>
        <button
          type="button"
          className="btn"
          disabled={create.isPending}
          onClick={() =>
            create.mutate(
              { year: last + 1, is_opening_year: false },
              { onSuccess: (made) => setYear(made.year) },
            )
          }
        >
          {last + 1} 年分を作る
        </button>
      </div>
      <ErrorNote error={create.error} />
    </>
  )
}

const MISMATCHED = '/books/journal-entries?mismatched=1'

/** 設定と合わない登録と、税制の条件。保存は止めず、直す場所を示す。 */
function Problems() {
  const { year, isOpen } = useYear()
  const { data, error } = useSettingsCheck(year.year)
  if (!isOpen) return null
  return (
    <section aria-label="設定の検査">
      <ErrorNote error={error} />
      {(data?.items.length ?? 0) > 0 && (
        <div className="note wa">
          <b>設定と合わないものがあります。</b>
          <ul>
            {data?.items.map((x) => (
              <li key={x.code}>
                {x.name}：{x.message}{' '}
                {x.link && !x.link.endsWith('tab=settings') && x.link !== MISMATCHED && (
                  <Link to={x.link}>確認する</Link>
                )}
              </li>
            ))}
          </ul>
          {(data?.mismatched_entry_count ?? 0) > 0 && (
            <Link to={MISMATCHED}>合わない仕訳 {data?.mismatched_entry_count} 件を見る</Link>
          )}
        </div>
      )}
    </section>
  )
}

/** 廃業した日。開業費の残りの償却と、特例の限度額に使う。 */
function ClosedBusiness() {
  const { year, isOpen } = useYear()
  const [day, setDay] = useState(year.closed_business_on ?? '')
  const save = useCommand((closed_business_on: string | null) =>
    unwrap(
      api.PATCH('/api/books/v1/fiscal-years/{year}', {
        params: { path: { year: year.year } },
        body: { closed_business_on },
      }),
    ),
  )
  return (
    <>
      <h2>廃業</h2>
      <form
        className="row"
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate(day || null)
        }}
      >
        <label className="row">
          この年に廃業した日（廃業していなければ空）
          <input
            type="date"
            className="in"
            min={year.book_start_date}
            max={`${year.year}-12-31`}
            disabled={!isOpen}
            value={day}
            onChange={(e) => setDay(e.target.value)}
          />
        </label>
        <button
          type="submit"
          className="btn"
          disabled={!isOpen || save.isPending || day === (year.closed_business_on ?? '')}
        >
          廃業日を保存する
        </button>
      </form>
      <ErrorNote error={save.error} />
    </>
  )
}

function OpeningTab() {
  const { year } = useYear()
  const { data, error } = useOpening(year.year)
  // 保存すると開始仕訳が変わり、入力欄を作り直すので、外側で持つ
  const [isSaved, setIsSaved] = useState(false)
  if (error) return <ErrorNote error={error} />
  if (!data) return <Loading />
  return (
    <>
      <OpeningForm key={data.entry?.id ?? 'new'} saved={data} onSaved={() => setIsSaved(true)} />
      {isSaved && (
        <div className="note in2" role="status" style={{ maxWidth: 640 }}>
          期首残高を保存しました。次は、<Link to="/books/imports">明細を取り込みます</Link>。
        </div>
      )}
    </>
  )
}

interface Row {
  key: number
  account: string
  amount: string
}

function OpeningForm({
  saved,
  onSaved,
}: {
  saved: Schemas['OpeningBalances']
  onSaved: () => void
}) {
  const { year, isOpen } = useYear()
  const { data: accounts = [] } = useAccounts()
  const [rows, setRows] = useState<Row[]>(() => [
    ...saved.lines.map((l, key) => ({ key, account: l.account_code, amount: yen(l.amount) })),
    { key: saved.lines.length, account: '', amount: '' },
  ])
  const save = useCommand(
    (input: Schemas['OpeningInput']) =>
      unwrap(
        api.PUT('/api/books/v1/fiscal-years/{year}/opening-balances', {
          params: { path: { year: year.year } },
          body: input,
        }),
      ),
    onSaved,
  )
  const filled = rows.filter((r) => r.account || r.amount)
  const capital = filled.reduce((sum, r) => {
    const amount = parseYen(r.amount) ?? 0
    const category = accounts.find((a) => a.code === r.account)?.category
    return sum + (category === 'LIABILITY' ? -amount : amount)
  }, 0)
  const valid = filled.every((r) => r.account && (parseYen(r.amount) ?? 0) > 0)
  const set = (key: number, values: Partial<Row>) =>
    setRows((before) => {
      const next = before.map((r) => (r.key === key ? { ...r, ...values } : r))
      const last = next.at(-1)
      return last && (last.account || last.amount)
        ? [...next, { key: last.key + 1, account: '', amount: '' }]
        : next
    })
  return (
    <form
      style={{ maxWidth: 640 }}
      onSubmit={(e) => {
        e.preventDefault()
        save.mutate({
          lines: filled.map((r) => ({ account_code: r.account, amount: parseYen(r.amount) ?? 0 })),
        })
      }}
    >
      <p>
        {year.is_opening_year
          ? '開業したときの残高を入力します。残高が無ければ省けます。'
          : `${year.year - 1} 年の貸借対照表の、期末の残高を入力します。`}
        元入金は計算するので、入力しません。
      </p>
      <p className="sub sm">
        例：普通預金、売掛金、前払金、工具器具備品（まだ償却していない額）、未払金、預り金、借入金。明細を取り込む口座の残高は、通帳の{' '}
        {year.book_start_date} より前の、最後の残高と合わせます。
      </p>
      <table>
        <thead>
          <tr>
            <th>資産と負債の科目</th>
            <th className="n">{year.book_start_date} の残高</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={r.key}>
              <td>
                <AccountSelect
                  label={`${i + 1} 行目の科目`}
                  value={r.account}
                  categories={['ASSET', 'LIABILITY']}
                  onChange={(account) => set(r.key, { account })}
                />
              </td>
              <td className="n">
                <input
                  className="in num"
                  inputMode="numeric"
                  aria-label={`${i + 1} 行目の残高`}
                  value={r.amount}
                  onChange={(e) => set(r.key, { amount: e.target.value })}
                />
              </td>
              <td>
                {rows.length > 1 && (r.account || r.amount) && (
                  <button
                    type="button"
                    className="link sm"
                    onClick={() => setRows(rows.filter((x) => x.key !== r.key))}
                  >
                    消す
                  </button>
                )}
              </td>
            </tr>
          ))}
          <tr>
            <td className="b">元入金（資産 − 負債）</td>
            <td className="n b">{yen(capital)}</td>
            <td />
          </tr>
        </tbody>
      </table>
      <ErrorNote error={save.error} />
      <div className="row end" style={{ marginTop: 16 }}>
        <button type="submit" className="btn pri" disabled={!valid || !isOpen || save.isPending}>
          期首残高を保存する
        </button>
      </div>
    </form>
  )
}
