import { useState } from 'react'

import { api, unwrap, type Schemas } from '../api/client'
import { useCommand, useSources, useTransactions } from '../api/hooks'
import { DateRange, ErrorNote, Loading } from '../components/ui'
import { addDays, readable, signed, yen } from '../format'
import { useYear } from '../year'

const DAY = 86_400_000
const apart = (a: string, b: string) => Math.abs(Date.parse(a) - Date.parse(b)) / DAY

/** 利用明細を、同じ支払いを表す銀行の取引に結び付ける。 */
export function LinkPanel({ line, onDone }: { line: Schemas['SourceLine']; onDone: () => void }) {
  const { isOpen } = useYear()
  const [from, setFrom] = useState(addDays(line.line_date, -7))
  const [to, setTo] = useState(addDays(line.line_date, 14))
  const [choice, setChoice] = useState('')
  const [reason, setReason] = useState('')
  const [excluding, setExcluding] = useState(false)
  const { data: sources = [] } = useSources()
  const parent = sources.find((s) => s.id === line.source_id)?.parent_source_id
  const { data, error } = useTransactions(
    { source_id: parent ?? '', ...(from && { from }), ...(to && { to }) },
    Boolean(parent),
  )
  const link = useCommand(
    (transaction_id: string, key) =>
      unwrap(
        api.POST('/api/books/v1/source-lines/{line_id}/link', {
          params: { path: { line_id: line.id }, header: key },
          body: { transaction_id },
        }),
      ),
    onDone,
  )
  const exclude = useCommand(
    (text: string, key) =>
      unwrap(
        api.POST('/api/books/v1/source-lines/{line_id}/exclude', {
          params: { path: { line_id: line.id }, header: key },
          body: { reason: text },
        }),
      ),
    onDone,
  )
  const name = readable(line.counterparty ?? line.description)
  const hasSameApproval = (t: Schemas['Transaction']) =>
    line.approval_no !== null && t.ledger_lines.some((l) => l.approval_no === line.approval_no)
  // 承認番号が同じもの、金額の差が小さいもの、日付が近いものを先に並べる
  const candidates = (data?.items ?? [])
    .filter((t) => t.direction === line.direction)
    .toSorted(
      (a, b) =>
        Number(hasSameApproval(b)) - Number(hasSameApproval(a)) ||
        Math.abs(a.amount - line.amount) - Math.abs(b.amount - line.amount) ||
        apart(a.line_date, line.line_date) - apart(b.line_date, line.line_date),
    )
  const picked = candidates.find((t) => t.id === choice)
  return (
    <div>
      <div className="big">
        {line.line_date}　{name ?? '名前なし'}　{yen(line.amount)} 円
      </div>
      <div className="sub sm">
        {line.source_name}の利用明細
        {line.original_currency &&
          `　現地の額 ${line.original_amount ?? ''} ${line.original_currency}`}
        {line.approval_no && `　承認番号 ${line.approval_no}`}
      </div>
      {line.is_pending && (
        <div className="note wa">
          まだ確定していない利用です。確定で額や日付が変わることがあります。確定した後のファイルを取り込むと、置き換わります。
        </div>
      )}
      <h2>同じ支払いの、銀行の取引を選ぶ</h2>
      <div className="row" style={{ marginBottom: 10 }}>
        <DateRange
          label="日付"
          from={from}
          to={to}
          onChange={(a, b) => {
            setFrom(a)
            setTo(b)
          }}
        />
      </div>
      <ErrorNote error={error} />
      {!data && !error && <Loading />}
      {data && candidates.length === 0 && (
        <p className="sub">この期間に取引がありません。日付の範囲を広げてください。</p>
      )}
      <div className="scroll">
        {candidates.map((t) => (
          <label key={t.id} className="pick">
            <input
              type="radio"
              name="transaction"
              checked={choice === t.id}
              onChange={() => setChoice(t.id)}
            />
            <span>{t.line_date}</span>
            <b style={{ width: 90, textAlign: 'right' }}>{yen(signed(t.direction, t.amount))}</b>
            <span className="tag">
              {t.status === 'posted' ? t.entry_accounts.join('、') : '未仕訳'}
            </span>
            {hasSameApproval(t) && <span className="tag ac">承認番号が同じ</span>}
            <span className="grow" />
            <span className="sub sm">
              日付の差 {apart(t.line_date, line.line_date)} 日　金額の差{' '}
              {yen(Math.abs(t.amount - line.amount))} 円
            </span>
          </label>
        ))}
      </div>
      {picked && (
        <div className="note in2">
          結び付けると、銀行の取引に{name ? `店名「${name}」` : '利用明細'}
          を表示します。計上は銀行の取引の 1 回だけです。
          {picked.status === 'posted' && '登録済みの仕訳は変わりません。'}
        </div>
      )}
      {excluding && (
        <label className="row" style={{ marginTop: 10 }}>
          対象外にする理由
          <input
            className="in"
            style={{ width: 280 }}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </label>
      )}
      <ErrorNote error={link.error ?? exclude.error} />
      <div className="row end" style={{ marginTop: 16 }}>
        <button
          type="button"
          className="btn"
          disabled={!isOpen || exclude.isPending || (excluding && !reason.trim())}
          onClick={() => {
            if (excluding) exclude.mutate(reason.trim())
            else setExcluding(true)
          }}
        >
          対象外にする
        </button>
        <button
          type="button"
          className="btn pri"
          disabled={!picked || !isOpen || link.isPending}
          onClick={() => link.mutate(choice)}
        >
          結び付ける
        </button>
      </div>
    </div>
  )
}
