import { useDeferredValue, useState } from 'react'
import { useSearchParams } from 'react-router'

import type { Schemas } from '../api/client'
import { useSourceLines, useTransactions } from '../api/hooks'
import { DateRange, ErrorNote, Loading, Tabs } from '../components/ui'
import { readable, signed, yen } from '../format'
import { useYear } from '../year'
import { BulkPosting } from './BulkPosting'
import { LinkPanel } from './LinkPanel'
import { NextStep } from './NextStep'
import { PostedPanel, PostingPanel } from './PostingPanel'

type Tab = 'unposted' | 'bulk' | 'posted' | 'lines'
const TABS: Tab[] = ['bulk', 'posted', 'lines']

export function TransactionsPage() {
  const { year } = useYear()
  const [params, setParams] = useSearchParams()
  const [from, setFrom] = useState(`${year.year}-01-01`)
  const [to, setTo] = useState(`${year.year}-12-31`)
  const [text, setText] = useState('')
  const q = useDeferredValue(text.trim())
  const requested = params.get('tab')
  const tab = TABS.find((x) => x === requested) ?? 'unposted'
  const range = { ...(from && { from }), ...(to && { to }), ...(q && { q }) }

  const transactions = useTransactions(
    { ...range, status: tab === 'posted' ? 'posted' : 'unposted' },
    tab === 'unposted' || tab === 'posted',
  )
  const counts = useTransactions({ ...range, status: 'unposted' })
  const lines = useSourceLines({ ...range, nature: 'DETAIL', link: 'unlinked' })
  // URL の変更は遅れて届くので、選んだ取引を先に持ち、その場で右の内容を切り替える
  const [chosen, setChosen] = useState<string | null>(null)
  const selected = chosen ?? params.get('id')
  const open = (next: Tab, id?: string) => {
    setChosen(id ?? null)
    setParams({ tab: next, ...(id && { id }) }, { replace: id !== undefined })
  }

  return (
    <>
      <h1>取引の仕訳</h1>
      <Tabs
        value={tab}
        onChange={(next) => open(next)}
        items={[
          ['unposted', `未仕訳 ${counts.data?.counts.unposted ?? ''}`],
          ['bulk', 'まとめて仕訳'],
          ['posted', '仕訳済み'],
          ['lines', `未結付の利用明細 ${lines.data?.total ?? ''}`],
        ]}
      />
      <div className="row" style={{ marginBottom: 14 }}>
        <DateRange
          label="期間"
          from={from}
          to={to}
          onChange={(a, b) => {
            setFrom(a)
            setTo(b)
          }}
        />
        <label className="row" style={{ marginLeft: 14 }}>
          検索
          <input
            className="in"
            type="search"
            placeholder="相手の名前、摘要"
            style={{ width: 230 }}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
        </label>
      </div>
      <ErrorNote error={transactions.error ?? lines.error} />
      {tab === 'bulk' && <BulkPosting range={{ ...(from && { from }), ...(to && { to }) }} q={q} />}
      {tab === 'lines' && lines.data && (
        <LineSplit lines={lines.data.items} selected={selected} onSelect={(id) => open(tab, id)} />
      )}
      {(tab === 'unposted' || tab === 'posted') && transactions.data && (
        <TransactionSplit
          tab={tab}
          items={transactions.data.items.filter((t) => t.status === tab)}
          selected={selected}
          onSelect={(id) => open(tab, id)}
        />
      )}
      {tab !== 'bulk' && (tab === 'lines' ? lines : transactions).isPending && <Loading />}
    </>
  )
}

function TransactionSplit({
  tab,
  items,
  selected,
  onSelect,
}: {
  tab: 'unposted' | 'posted'
  items: Schemas['Transaction'][]
  selected: string | null
  onSelect: (id: string) => void
}) {
  // 確定やまとめで移ってきた取引
  const [advanced, setAdvanced] = useState<string | null>(null)
  const index = items.findIndex((t) => t.id === selected)
  const current = items[index] ?? items[0]
  if (!current) {
    return (
      <>
        <p className="sub">
          {tab === 'unposted' ? '未仕訳の取引はありません。' : '仕訳済みの取引はありません。'}
        </p>
        {tab === 'unposted' && <NextStep />}
      </>
    )
  }
  // 確定すると一覧から消えるので、次の取引を先に決めておく
  const position = Math.max(index, 0)
  const following = items[position + 1] ?? items[position - 1]
  return (
    <div className="split">
      <div className="l scroll">
        <table>
          <thead>
            <tr>
              <th>日付</th>
              <th>相手 / 摘要</th>
              <th className="n">金額</th>
            </tr>
          </thead>
          <tbody>
            {items.map((t) => (
              <tr
                key={t.id}
                className={`pick-row ${t.id === current.id ? 'on' : ''}`}
                aria-current={t.id === current.id}
                onClick={() => onSelect(t.id)}
              >
                <td>
                  <button type="button" className="row-button" onClick={() => onSelect(t.id)}>
                    {t.line_date}
                  </button>
                </td>
                <td>
                  {readable(t.counterparty ?? t.description) ?? (
                    <span className="faint">名前なし</span>
                  )}
                  {t.is_card_refund && (
                    <>
                      {' '}
                      <span className="tag wa">返金</span>
                    </>
                  )}
                  {t.entry_accounts.length > 0 && (
                    <>
                      {' '}
                      <span className="tag">{t.entry_accounts.join('、')}</span>
                    </>
                  )}
                </td>
                <td className="n">{yen(signed(t.direction, t.amount))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="r">
        {tab === 'unposted' ? (
          <PostingPanel
            // まとめると口座の行が変わるので、同じ取引でも入力欄を作り直す
            key={`${current.id}-${current.is_merged}`}
            transaction={current}
            takesFocus={advanced !== null}
            onDone={() => {
              setAdvanced(current.id)
              if (following) onSelect(following.id)
            }}
            onMerged={(id) => {
              setAdvanced(current.id)
              onSelect(id)
            }}
          />
        ) : (
          <PostedPanel key={current.id} transaction={current} />
        )}
      </div>
    </div>
  )
}

function LineSplit({
  lines,
  selected,
  onSelect,
}: {
  lines: Schemas['SourceLine'][]
  selected: string | null
  onSelect: (id: string) => void
}) {
  const index = lines.findIndex((l) => l.id === selected)
  const current = lines[index] ?? lines[0]
  if (!current) return <p className="sub">結び付いていない利用明細はありません。</p>
  const position = Math.max(index, 0)
  const following = lines[position + 1] ?? lines[position - 1]
  return (
    <div className="split">
      <div className="l scroll">
        <table>
          <thead>
            <tr>
              <th>利用日</th>
              <th>店名</th>
              <th className="n">金額</th>
            </tr>
          </thead>
          <tbody>
            {lines.map((l) => (
              <tr
                key={l.id}
                className={`pick-row ${l.id === current.id ? 'on' : ''}`}
                aria-current={l.id === current.id}
                onClick={() => onSelect(l.id)}
              >
                <td>
                  <button type="button" className="row-button" onClick={() => onSelect(l.id)}>
                    {l.line_date}
                  </button>
                </td>
                <td>
                  {readable(l.counterparty ?? l.description) ?? (
                    <span className="faint">名前なし</span>
                  )}
                  {l.is_pending && (
                    <>
                      {' '}
                      <span className="tag wa">未確定</span>
                    </>
                  )}
                </td>
                <td className="n">{yen(l.direction === 'OUT' ? l.amount : -l.amount)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="r">
        <LinkPanel
          key={current.id}
          line={current}
          onDone={() => {
            if (following) onSelect(following.id)
          }}
        />
      </div>
    </div>
  )
}
