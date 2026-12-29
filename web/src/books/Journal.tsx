import { useDeferredValue, useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import { api, toApiError, unwrap, type Schemas } from '../api/client'
import { useCommand, useEntries, useEntry, useSources } from '../api/hooks'
import { EntryEditor } from '../components/EntryEditor'
import {
  fromEntry,
  grossLines,
  INLINE_ERRORS,
  isComplete,
  newLine,
  toContent,
  type Draft,
} from '../components/entry'
import { AccountSelect, PartnerSelect } from '../components/selects'
import { DateRange, Dialog, ErrorNote, Field, Loading } from '../components/ui'
import { actorName, dateTime, parseYen, yen } from '../format'
import { useYear } from '../year'
import { BulkReverseDialog } from './BulkReversal'
import {
  AttachButton,
  documentMark,
  HandlingButtons,
  HandlingState,
  isWithoutDocument,
} from './DocumentHandling'
import { EntryLines } from './EntryLines'
import { LedgerFiles } from './Reports'

type Entry = Schemas['JournalEntry']

// 証憑の無い経費の一覧で、切り替えて見る扱い
const HANDLINGS = [
  ['UNDECIDED', '決まっていない'],
  ['PAPER', '紙で保管している'],
  ['NONE', '領収書は無い'],
] as const
type Handling = (typeof HANDLINGS)[number][0]

export function JournalPage() {
  const { year, isOpen } = useYear()
  const [params, setParams] = useSearchParams()
  const [from, setFrom] = useState(`${year.year}-01-01`)
  const [to, setTo] = useState(`${year.year}-12-31`)
  const [min, setMin] = useState('')
  const [max, setMax] = useState('')
  const [partner, setPartner] = useState('')
  const [account, setAccount] = useState('')
  const [text, setText] = useState('')
  const [effective, setEffective] = useState(true)
  // 計算を止めている年分の、消費税の精算
  const isSettlement = params.get('new') === 'consumption-tax'
  const isAdjustment = isSettlement || params.get('new') === 'adjustment'
  const [mode, setMode] = useState<'new' | 'correct' | 'reverse' | 'bulk-reverse' | null>(
    isAdjustment ? 'new' : null,
  )
  const undocumented = params.get('undocumented') === '1'
  const [handling, setHandling] = useState<Handling>('UNDECIDED')
  const [picked, setPicked] = useState<string[]>([])
  const mismatched = params.get('mismatched') === '1'
  const id = params.get('id') ?? undefined
  const q = useDeferredValue(text.trim())
  const low = parseYen(min)
  const high = parseYen(max)
  const list = useEntries({
    ...(from && { from }),
    ...(to && { to }),
    ...(low !== null && { min_amount: low }),
    ...(high !== null && { max_amount: high }),
    ...(partner && { partner_id: partner }),
    ...(account && { account_code: account }),
    ...(q && { q }),
    ...(undocumented && { document_status: handling }),
    ...(mismatched && { mismatched_year: year.year }),
    effective_only: effective,
  })
  const entry = useEntry(id)
  // 絞り込みを変えて見えなくなった仕訳は、まとめた操作の対象にしない
  const pickedIds = new Set(picked)
  const chosen = (list.data?.items ?? []).filter((e) => pickedIds.has(e.id))
  const withoutDocument = chosen.filter(isWithoutDocument)

  const select = (next: string | null) => {
    const values = new URLSearchParams(params)
    if (next) values.set('id', next)
    else values.delete('id')
    setParams(values, { replace: true })
  }

  if (mode === 'new') {
    return (
      <EntryForm
        title={
          isSettlement
            ? `${year.year} 年分の消費税の精算を登録`
            : isAdjustment
              ? '決算の仕訳を登録'
              : '仕訳を登録'
        }
        adjustment={isAdjustment}
        settles={isSettlement ? year.year : null}
        initial={{
          date: isAdjustment ? `${year.year}-12-31` : '',
          description: isSettlement ? `${year.year} 年分の消費税` : '',
          documents: [],
          lines: [newLine('DEBIT'), newLine('CREDIT')],
        }}
        onCancel={() => setMode(null)}
        onDone={(created) => {
          setMode(null)
          select(created.id)
        }}
      />
    )
  }
  if (mode === 'correct' && entry.data) {
    return (
      <CorrectForm
        entry={entry.data}
        onCancel={() => setMode(null)}
        onDone={(created) => {
          setMode(null)
          select(created.id)
        }}
      />
    )
  }

  return (
    <>
      <h1>仕訳帳</h1>
      <div className="row" style={{ marginBottom: 8 }}>
        <DateRange
          label="期間"
          from={from}
          to={to}
          onChange={(a, b) => {
            setFrom(a)
            setTo(b)
          }}
        />
        <span className="lb">金額</span>
        <input
          className="in num"
          style={{ width: 80 }}
          aria-label="金額の下限"
          value={min}
          onChange={(e) => setMin(e.target.value)}
        />
        <span className="sub">〜</span>
        <input
          className="in num"
          style={{ width: 80 }}
          aria-label="金額の上限"
          value={max}
          onChange={(e) => setMax(e.target.value)}
        />
        <PartnerSelect
          label="取引先"
          empty="取引先: すべて"
          value={partner}
          onChange={setPartner}
        />
        <AccountSelect label="科目" empty="科目: すべて" value={account} onChange={setAccount} />
        <input
          className="in"
          type="search"
          aria-label="摘要の検索"
          placeholder="摘要"
          style={{ flex: '1 1 90px', maxWidth: 230 }}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      </div>
      <div className="row" style={{ marginBottom: 10 }}>
        <label className="plain sm">
          <input
            type="checkbox"
            checked={effective}
            onChange={(e) => setEffective(e.target.checked)}
          />
          訂正前の仕訳と反対仕訳を隠す
        </label>
        {undocumented && (
          <select
            className="in"
            aria-label="証憑の扱い"
            value={handling}
            onChange={(e) => {
              setHandling(e.target.value as Handling)
              setPicked([])
            }}
          >
            {HANDLINGS.map(([value, name]) => (
              <option key={value} value={value}>
                {name}
              </option>
            ))}
          </select>
        )}
        {undocumented && (
          <span className="tag wa">
            証憑の無い経費だけ{' '}
            <button type="button" className="link" onClick={() => setParams({})}>
              解除
            </button>
          </span>
        )}
        {mismatched && (
          <span className="tag wa">
            年分の設定と合わない仕訳だけ{' '}
            <button type="button" className="link" onClick={() => setParams({})}>
              解除
            </button>
          </span>
        )}
        <span className="grow" />
        <LedgerFiles name="journal" />
        <button type="button" className="btn pri" disabled={!isOpen} onClick={() => setMode('new')}>
          仕訳を登録
        </button>
      </div>
      {undocumented && (
        <p className="sub">
          経費ごとに、ファイルを付けるか、紙で保管しているか、領収書が無いかを決めます。決まっていない経費が残っていると、決算を締められません。
        </p>
      )}
      <div className="row" style={{ marginBottom: 10 }}>
        <div className="row" role="group" aria-label="まとめて決める">
          <span>選んだ {chosen.length} 件</span>
          {!undocumented && (
            <span className="sub">うち証憑の無い経費 {withoutDocument.length} 件を</span>
          )}
          <HandlingButtons
            entries={withoutDocument}
            disabled={!isOpen}
            onDone={() => setPicked([])}
          />
        </div>
        <span className="grow" />
        <button
          type="button"
          className="btn s"
          disabled={!isOpen || chosen.length === 0}
          onClick={() => setMode('bulk-reverse')}
        >
          まとめて取り消す
        </button>
      </div>
      <ErrorNote error={list.error} />
      {!list.data && !list.error && <Loading />}
      {list.data?.items.length === 0 && <p className="sub">仕訳はありません。</p>}
      {list.data && list.data.items.length > 0 && (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>
                  <input
                    type="checkbox"
                    aria-label="すべて選ぶ"
                    disabled={!isOpen}
                    checked={chosen.length === list.data.items.length}
                    onChange={(e) =>
                      setPicked(e.target.checked ? list.data.items.map((x) => x.id) : [])
                    }
                  />
                </th>
                <th className="n">番号</th>
                <th>取引日</th>
                <th>借方</th>
                <th>貸方</th>
                <th className="n">金額</th>
                <th>摘要</th>
                <th className="n">証憑</th>
                {undocumented && <th aria-label="ファイル" />}
              </tr>
            </thead>
            <tbody>
              {list.data.items.map((e) => (
                <tr
                  key={e.id}
                  className={`pick-row ${e.id === id ? 'on' : ''}`}
                  aria-current={e.id === id}
                  onClick={() => select(e.id)}
                >
                  <td onClick={(event) => event.stopPropagation()}>
                    <input
                      type="checkbox"
                      aria-label={`仕訳 ${e.entry_no} を選ぶ`}
                      disabled={!isOpen}
                      checked={pickedIds.has(e.id)}
                      onChange={(event) =>
                        setPicked(
                          event.target.checked
                            ? [...picked, e.id]
                            : picked.filter((x) => x !== e.id),
                        )
                      }
                    />
                  </td>
                  <td className="n">
                    <button type="button" className="row-button" onClick={() => select(e.id)}>
                      {e.entry_no}
                    </button>
                  </td>
                  <td>{e.entry_date}</td>
                  <td>{accountNames(e, 'DEBIT')}</td>
                  <td>{accountNames(e, 'CREDIT')}</td>
                  <td className="n">{yen(e.amount)}</td>
                  <td>
                    {e.description} <StateTag entry={e} />
                  </td>
                  <td className="n">{documentMark(e)}</td>
                  {undocumented && (
                    <td className="n" onClick={(event) => event.stopPropagation()}>
                      <AttachButton entry={e} disabled={!isOpen} />
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <ErrorNote error={entry.error} />
      {entry.data && (
        <EntryDetail
          entry={entry.data}
          onSelect={select}
          onCorrect={() => setMode('correct')}
          onReverse={() => setMode('reverse')}
        />
      )}
      {mode === 'reverse' && entry.data && (
        <ReverseDialog entry={entry.data} onClose={() => setMode(null)} />
      )}
      {mode === 'bulk-reverse' && (
        <BulkReverseDialog
          entries={chosen}
          onExclude={(ids) => setPicked(picked.filter((x) => !ids.includes(x)))}
          onSaved={() => {
            setMode(null)
            setPicked([])
          }}
          onClose={() => setMode(null)}
        />
      )}
    </>
  )
}

/** ほかの機能が作った仕訳を、直す場所。 */
function ManagerLink({ manager }: { manager: Schemas['EntryManager'] }) {
  switch (manager.kind) {
    case 'OPENING':
      return <Link to={`/books/years/${manager.id}`}>期首残高の入力で直す</Link>
    case 'INVOICE':
      return <Link to={`/books/invoices?tab=all&id=${manager.id}`}>請求の画面で直す</Link>
    case 'SETTLEMENT':
      return <Link to="/books/invoices?tab=all">売掛金の画面で、消込を取り消して直す</Link>
    case 'ASSET':
      return <Link to={`/books/assets?id=${manager.id}`}>固定資産の画面で直す</Link>
    case 'DISPOSAL':
      return <Link to={`/books/assets?id=${manager.id}`}>固定資産の画面で、取り消して直す</Link>
    case 'DEPRECIATION':
    case 'APPORTIONMENT':
      return <Link to={`/books/years/${manager.id}?tab=adjustments`}>年分の決算で作り直す</Link>
  }
}

function StateTag({ entry }: { entry: Entry }) {
  if (entry.kind === 'REVERSAL') return <span className="tag wa">反対仕訳</span>
  if (!entry.reversed_by) return null
  return <span className="tag wa">{entry.corrected_by ? '訂正前' : '取り消し済み'}</span>
}

function accountNames(entry: Entry, side: 'DEBIT' | 'CREDIT'): string {
  const lines = grossLines(entry).filter((l) => l.side === side)
  const first = lines[0]?.account_name ?? ''
  return lines.length > 1 ? `${first} ほか ${lines.length - 1} 行` : first
}

function EntryDetail({
  entry,
  onSelect,
  onCorrect,
  onReverse,
}: {
  entry: Entry
  onSelect: (id: string) => void
  onCorrect: () => void
  onReverse: () => void
}) {
  const { isOpen } = useYear()
  const history = [
    ['訂正前', entry.corrects],
    ['訂正後', entry.corrected_by],
    ['打ち消した仕訳', entry.reverses],
    ['反対仕訳', entry.reversed_by],
  ] as const
  const shown = history.filter(([, ref]) => ref)
  return (
    <section className="box" style={{ marginTop: 20 }} aria-label={`仕訳 ${entry.entry_no}`}>
      <div className="row">
        <b className="big">
          仕訳 {entry.entry_no}　{entry.entry_date}
        </b>
        <StateTag entry={entry} />
        <span className="grow" />
        <span className="sub sm">
          入力 {dateTime(entry.posted_at)}　{actorName(entry.actor)}
        </span>
      </div>
      <EntryLines entry={entry} />
      <dl className="kv">
        <dt>摘要</dt>
        <dd>{entry.description || <span className="faint">なし</span>}</dd>
        <dt>もとの取引</dt>
        <dd>
          {entry.transactions.length === 0 && <span className="faint">なし</span>}
          {entry.transactions.map((t) => (
            <div key={t.id}>
              <Link to={`/books/transactions?tab=posted&id=${t.id}`}>
                {t.source_name}　{t.line_date}　{yen(t.signed_amount)}
              </Link>
            </div>
          ))}
        </dd>
        <dt>証憑</dt>
        <dd className="row">
          <HandlingState entry={entry} />
          {entry.documents.map((d) => (
            <Link key={d.id} to={`/books/documents?id=${d.id}`}>
              {d.file_name}
            </Link>
          ))}
          {entry.kind !== 'REVERSAL' && !entry.reversed_by && (
            <AttachButton entry={entry} disabled={!isOpen} />
          )}
          {isWithoutDocument(entry) && <HandlingButtons entries={[entry]} disabled={!isOpen} />}
        </dd>
        {(shown.length > 0 || entry.reason) && (
          <>
            <dt>履歴</dt>
            <dd className="row">
              {shown.map(([label, ref]) => (
                <span key={label}>
                  {label}{' '}
                  <button type="button" className="link" onClick={() => onSelect(ref?.id ?? '')}>
                    仕訳 {ref?.entry_no}
                  </button>
                </span>
              ))}
              {entry.reason && <span className="sub">理由: {entry.reason}</span>}
            </dd>
          </>
        )}
      </dl>
      <div className="row end">
        {entry.managed_by && !entry.reversed_by && <ManagerLink manager={entry.managed_by} />}
        {entry.is_changeable && (
          <>
            <button type="button" className="btn" disabled={!isOpen} onClick={onReverse}>
              取り消す
            </button>
            <button type="button" className="btn" disabled={!isOpen} onClick={onCorrect}>
              訂正する
            </button>
          </>
        )}
      </div>
    </section>
  )
}

function EntryForm({
  title,
  adjustment: isAdjustment,
  settles,
  initial,
  onDone,
  onCancel,
}: {
  title: string
  /** 決算の仕訳として登録する。月ごとの比較から除ける。 */
  adjustment: boolean
  /** 消費税の精算の仕訳として登録する年分。 */
  settles: number | null
  initial: Draft
  onDone: (entry: Entry) => void
  onCancel: () => void
}) {
  const [draft, setDraft] = useState(initial)
  const [adjustment, setAdjustment] = useState(isAdjustment)
  const create = useCommand((body: Schemas['EntryContent'], key) =>
    unwrap(
      api.POST('/api/books/v1/journal-entries', {
        params: { header: key },
        body:
          settles === null
            ? { ...body, kind: adjustment ? 'ADJUSTMENT' : 'NORMAL' }
            : {
                ...body,
                kind: 'ADJUSTMENT',
                adjustment_type: 'CONSUMPTION_TAX',
                target_year: settles,
              },
      }),
    ),
  )
  return (
    <form
      style={{ maxWidth: 820 }}
      onSubmit={(e) => {
        e.preventDefault()
        if (isComplete(draft)) create.mutate(toContent(draft), { onSuccess: onDone })
      }}
    >
      <h1>{title}</h1>
      <EntryEditor
        draft={draft}
        onChange={setDraft}
        error={create.error ? toApiError(create.error) : null}
      />
      <label className="plain">
        <input
          type="checkbox"
          checked={adjustment}
          disabled={settles !== null}
          onChange={(e) => setAdjustment(e.target.checked)}
        />
        決算の仕訳にする（年末の修正や、貸倒引当金など）
      </label>
      <ErrorNote error={create.error} inline={INLINE_ERRORS} />
      <div className="row end actions">
        <button type="button" className="btn" onClick={onCancel}>
          やめる
        </button>
        <button type="submit" className="btn pri" disabled={!isComplete(draft) || create.isPending}>
          登録する
        </button>
      </div>
    </form>
  )
}

interface CorrectProps {
  entry: Entry
  onDone: (entry: Entry) => void
  onCancel: () => void
}

/** 固定する行が決まるまで、入力を始めない。 */
function CorrectForm(props: CorrectProps) {
  const { data, error } = useSources()
  if (error) return <ErrorNote error={error} />
  return data ? <CorrectFields {...props} sources={data} /> : <Loading />
}

function CorrectFields({
  entry,
  sources,
  onDone,
  onCancel,
}: CorrectProps & { sources: Schemas['ImportSource'][] }) {
  // 取引から作った仕訳では、口座の行を明細の金額のままにする
  const names = entry.transactions.map((t) => t.source_name)
  const fixed = sources
    .filter((s) => names.includes(s.name))
    .flatMap((s) => (s.ledger_account_code ? [s.ledger_account_code] : []))
  const [draft, setDraft] = useState(() => fromEntry(entry, fixed))
  const [reason, setReason] = useState('')
  const correct = useCommand((body: Schemas['CorrectionInput'], key) =>
    unwrap(
      api.POST('/api/books/v1/journal-entries/{entry_id}/correct', {
        params: { path: { entry_id: entry.id }, header: key },
        body,
      }),
    ),
  )
  const error = correct.error ? toApiError(correct.error) : null
  return (
    <form
      style={{ maxWidth: 820 }}
      onSubmit={(e) => {
        e.preventDefault()
        if (isComplete(draft) && reason.trim())
          correct.mutate(
            { reason: reason.trim(), entry: toContent(draft) },
            { onSuccess: (result) => onDone(result.entry) },
          )
      }}
    >
      <h1>仕訳 {entry.entry_no} を訂正</h1>
      <div className="note in2">
        元の仕訳は消えません。反対仕訳で打ち消し、正しい内容の仕訳を新しい番号で登録します。
      </div>
      <EntryEditor
        draft={draft}
        onChange={setDraft}
        prefix="/entry"
        fixedDate={entry.transactions.length > 0}
        error={error}
      />
      <Field label="訂正の理由（必須）" error={error?.at('/reason')}>
        <input
          className="in"
          required
          maxLength={200}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
      </Field>
      <ErrorNote error={correct.error} inline={INLINE_ERRORS} />
      <div className="row end actions">
        <button type="button" className="btn" onClick={onCancel}>
          やめる
        </button>
        <button
          type="submit"
          className="btn pri"
          disabled={!isComplete(draft) || !reason.trim() || correct.isPending}
        >
          訂正する
        </button>
      </div>
    </form>
  )
}

function ReverseDialog({ entry, onClose }: { entry: Entry; onClose: () => void }) {
  const [reason, setReason] = useState('')
  const reverse = useCommand((body: Schemas['ReversalInput'], key) =>
    unwrap(
      api.POST('/api/books/v1/journal-entries/{entry_id}/reverse', {
        params: { path: { entry_id: entry.id }, header: key },
        body,
      }),
    ),
  )
  return (
    <Dialog title={`仕訳 ${entry.entry_no} を取り消す`} onClose={onClose}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          reverse.mutate({ reason: reason.trim() }, { onSuccess: onClose })
        }}
      >
        <EntryLines entry={entry} />
        <p>
          反対仕訳を登録して打ち消します。元の仕訳は残ります。
          {entry.transactions.length > 0 && 'もとの取引は、未仕訳に戻ります。'}
        </p>
        <Field label="取り消しの理由（必須）">
          <input
            className="in"
            required
            maxLength={200}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </Field>
        <ErrorNote error={reverse.error} />
        <div className="row end" style={{ marginTop: 14 }}>
          <button type="button" className="btn" onClick={onClose}>
            やめる
          </button>
          <button type="submit" className="btn pri" disabled={!reason.trim() || reverse.isPending}>
            取り消す
          </button>
        </div>
      </form>
    </Dialog>
  )
}
