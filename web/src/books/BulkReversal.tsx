import { useState } from 'react'

import { api, unwrap, type Schemas } from '../api/client'
import { useCommand, useReload, useReversalCheck } from '../api/hooks'
import { Dialog, ErrorNote, Field, Loading } from '../components/ui'

type Entry = Schemas['JournalEntry']

/** 選んだ仕訳を、同じ理由でまとめて取り消す。 */
export function BulkReverseDialog({
  entries,
  onExclude,
  onSaved,
  onClose,
}: {
  entries: Entry[]
  /** 取り消せない仕訳を、選択から外す。 */
  onExclude: (ids: string[]) => void
  onSaved: () => void
  onClose: () => void
}) {
  const [reason, setReason] = useState('')
  const ids = entries.map((e) => e.id)
  const reverse = useCommand(
    (body: Schemas['BulkReversalInput'], key) =>
      unwrap(
        api.POST('/api/books/v1/journal-entries/bulk-reversal', { params: { header: key }, body }),
      ),
    onSaved,
  )
  // 取り消しを始めたら止める。取り消した仕訳を、もう一度確かめないため
  const check = useReversalCheck(ids, reverse.isIdle || reverse.isError)
  const reload = useReload()
  const obstacles = check.data?.obstacles ?? []
  const isReady = check.data !== undefined && !check.isFetching && obstacles.length === 0
  const close = () => {
    // ほかの画面で変わったために取り消せないと、一覧も古い
    if (obstacles.length > 0) reload()
    onClose()
  }
  return (
    <Dialog
      title={`選んだ仕訳を取り消す　${entries.length} 件`}
      wide={obstacles.length > 0}
      isLocked={reverse.isPending}
      onClose={close}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault()
          reverse.mutate(
            { entry_ids: ids, reason: reason.trim() },
            // 確かめた後に、ほかの画面で変わったとき
            { onError: () => void check.refetch() },
          )
        }}
      >
        {check.isPending && <Loading />}
        <ErrorNote error={check.error} />
        {obstacles.length > 0 && (
          <Obstacles
            entries={entries}
            obstacles={obstacles}
            onExclude={() => {
              onExclude(obstacles.map((x) => x.entry_id))
              reverse.reset()
              reload()
              if (obstacles.length === entries.length) onClose()
            }}
          />
        )}
        <p>
          仕訳ごとに反対仕訳を登録して打ち消します。元の仕訳は残ります。
          {check.data &&
            check.data.transaction_count > 0 &&
            `もとの取引 ${check.data.transaction_count} 件は、未仕訳に戻ります。`}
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
        <p className="sub">選んだ仕訳のすべてに、同じ理由を付けます。</p>
        <ErrorNote error={reverse.error} />
        <div className="row end" style={{ marginTop: 14 }}>
          <button type="button" className="btn" disabled={reverse.isPending} onClick={close}>
            やめる
          </button>
          <button
            type="submit"
            className="btn pri"
            disabled={!isReady || !reason.trim() || reverse.isPending}
          >
            {entries.length} 件を取り消す
          </button>
        </div>
      </form>
    </Dialog>
  )
}

function Obstacles({
  entries,
  obstacles,
  onExclude,
}: {
  entries: Entry[]
  obstacles: Schemas['ReversalObstacle'][]
  onExclude: () => void
}) {
  const byId = new Map(entries.map((e) => [e.id, e]))
  return (
    <>
      <div className="note wa" role="status">
        取り消せない仕訳が {obstacles.length} 件あります。
        {obstacles.length < entries.length
          ? '選択から外すと、残りを取り消せます。'
          : '取り消せる仕訳はありません。'}
      </div>
      <div style={{ maxHeight: 260, overflow: 'auto' }}>
        <table aria-label="取り消せない仕訳">
          <thead>
            <tr>
              <th className="n">番号</th>
              <th>取引日</th>
              <th>摘要</th>
              <th>理由</th>
            </tr>
          </thead>
          <tbody>
            {obstacles.map((x) => (
              <tr key={x.entry_id}>
                <td className="n">{x.entry_no}</td>
                <td style={{ whiteSpace: 'nowrap' }}>{byId.get(x.entry_id)?.entry_date}</td>
                <td>{byId.get(x.entry_id)?.description}</td>
                <td>
                  {x.message}
                  {x.payments.length > 0 &&
                    `（仕訳 ${x.payments.map((p) => p.entry_no).join('、')}）`}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="row end" style={{ margin: '10px 0' }}>
        <button type="button" className="btn" onClick={onExclude}>
          {obstacles.length} 件を選択から外す
        </button>
      </div>
    </>
  )
}
