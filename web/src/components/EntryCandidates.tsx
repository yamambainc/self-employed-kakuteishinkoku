import { useId, useState } from 'react'

import type { Schemas } from '../api/client'
import { useDocumentCandidates, useYears } from '../api/hooks'
import { yen } from '../format'
import { hasAmount } from './entry'
import { ErrorNote, Loading } from './ui'

type Entry = Schemas['JournalEntry']

/** 証憑の金額と一致することで、利用者の代わりに選んだ仕訳 */
export interface EntryMatch {
  id?: string
  /** 選んだ理由 */
  reason?: string
  /** 確かめてほしいこと */
  warnings?: string[]
  /** 一致する仕訳があるのに、選ばなかった理由 */
  unavailable?: string | undefined
}

/** 証憑を結び付ける仕訳を、候補から 1 つ選ぶ。 */
export function EntryCandidates({
  day,
  amount,
  selected,
  onSelect,
  match = {},
  none,
  exclude = [],
}: {
  /** 証憑の取引日と金額。近い仕訳を上に出す。 */
  day: string
  amount: number | null
  selected: Entry | null
  onSelect: (entry: Entry | null) => void
  match?: EntryMatch
  /** 結び付けないことを選ぶ行の文。無ければ、その行を出さない。 */
  none?: string
  /** 結び付け済みの仕訳の ID */
  exclude?: string[]
}) {
  const [text, setText] = useState('')
  const group = useId()
  const q = text.trim()
  const { data, error } = useDocumentCandidates({
    // 年を入力している途中の日付は、まだ使わない
    ...(/^2\d{3}-/.test(day) && { date: day }),
    ...(amount !== null && { amount }),
    ...(q && { q }),
  })
  const { data: years } = useYears()
  const closed = new Set(years?.items.filter((y) => y.state === 'CLOSED').map((y) => y.year))
  const found = (data?.items ?? []).filter((e) => !exclude.includes(e.id))
  // 条件を変えて候補から外れても、選んだ仕訳は見えるままにする
  const isMatched = (e: Entry) => e.id === match.id && e.id === selected?.id
  const items =
    selected && (isMatched(selected) || !found.some((e) => e.id === selected.id))
      ? [selected, ...found.filter((e) => e.id !== selected.id)]
      : found
  return (
    <fieldset className="plain" style={{ marginBottom: 14 }}>
      <legend className="b">結び付ける仕訳</legend>
      <input
        className="in"
        style={{ width: 260, marginBottom: 8 }}
        aria-label="仕訳を探す"
        placeholder="摘要か取引先の名前"
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          // 探す途中の Enter で、登録しない
          if (e.key === 'Enter') e.preventDefault()
        }}
      />
      <ErrorNote error={error} />
      {none && (
        <label className="pick">
          <input
            type="radio"
            name={group}
            checked={selected === null}
            onChange={() => onSelect(null)}
          />
          {none}
          {selected === null && match.unavailable && (
            <span className="tag wa">{match.unavailable}</span>
          )}
        </label>
      )}
      {!data && !error && <Loading />}
      {data && items.length === 0 && <p className="sub">仕訳は見つかりません。</p>}
      <div style={{ maxHeight: 230, overflowY: 'auto' }}>
        {items.map((e) => (
          <label key={e.id} className="pick">
            <input
              type="radio"
              name={group}
              checked={selected?.id === e.id}
              onChange={() => onSelect(e)}
            />
            <span>{e.entry_date}</span>
            <b>{yen(e.amount)}</b>
            <span>
              仕訳 {e.entry_no}　{names(e, 'DEBIT')} / {names(e, 'CREDIT')}
            </span>
            <span className="sub sm">
              {[...new Set([e.description, ...e.lines.map((l) => l.partner_name)])]
                .filter(Boolean)
                .join('　')}
            </span>
            <span className="grow" />
            {isMatched(e) && <span className="tag ac">{match.reason}</span>}
            {isMatched(e) &&
              match.warnings?.map((w) => (
                <span key={w} className="tag wa">
                  {w}
                </span>
              ))}
            {amount !== null && hasAmount(e, amount) && !isMatched(e) && (
              <span className="tag ac">同じ額</span>
            )}
            {e.documents.length > 0 && <span className="tag">証憑あり</span>}
            {e.document_status === 'UNDECIDED' && <span className="tag wa">証憑なし</span>}
            {closed.has(e.year) && <span className="tag">締めた年分</span>}
          </label>
        ))}
      </div>
      {data && data.total > data.items.length && (
        <p className="sub sm">
          {data.total} 件のうち、合いそうな {data.items.length}{' '}
          件です。ほかの仕訳は、名前で探してください。
        </p>
      )}
    </fieldset>
  )
}

const names = (entry: Entry, side: 'DEBIT' | 'CREDIT') =>
  [...new Set(entry.lines.filter((l) => l.side === side).map((l) => l.account_name))].join('、')

/** 行の取引先。2 つ以上あれば、どれかを決めない。 */
export function onlyPartner(ids: (string | null)[]): string {
  const found = [...new Set(ids.filter(Boolean))]
  return found.length === 1 ? (found[0] ?? '') : ''
}
