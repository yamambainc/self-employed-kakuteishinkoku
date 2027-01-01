import { useState } from 'react'

import type { Schemas } from '../api/client'
import { useDocuments } from '../api/hooks'
import { DOCUMENT_KINDS, yen } from '../format'
import { DocumentForm } from './DocumentForm'
import { Dialog, Loading } from './ui'

/** 仕訳に結び付ける証憑を、登録済みから選ぶか、新しく登録する。 */
export function DocumentPicker({
  date,
  amount,
  partner = '',
  entry,
  chosen,
  onPick,
  onClose,
}: {
  date: string
  amount: number
  partner?: string
  /** 登録済みの仕訳に付けるとき。新しいファイルは、登録と同時に結び付け、onPick を呼ばない。 */
  entry?: Schemas['JournalEntry']
  chosen: string[]
  onPick: (document: { id: string; file_name: string }) => void
  onClose: () => void
}) {
  const [file, setFile] = useState<File | null>(null)
  const { data } = useDocuments({ linked: false })
  const candidates = (data?.items ?? []).filter((d) => !chosen.includes(d.id))
  // 金額が一致するものを先に並べる
  const sorted = candidates.toSorted(
    (a, b) => Number(b.amount === amount) - Number(a.amount === amount),
  )
  return (
    <Dialog title="証憑を追加" wide onClose={onClose}>
      {file ? (
        <DocumentForm
          file={file}
          date={date}
          amount={amount}
          partner={partner}
          entry={entry}
          submit={entry ? '登録して結び付ける' : '登録して追加する'}
          onDone={entry ? onClose : onPick}
          onCancel={() => setFile(null)}
        />
      ) : (
        <>
          <label className="btn">
            新しいファイルを選ぶ
            <input
              type="file"
              hidden
              data-testid="picker-file"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            />
          </label>
          <h2 style={{ fontSize: 15, marginTop: 18 }}>まだ仕訳に結び付いていない証憑</h2>
          {!data && <Loading />}
          {data && sorted.length === 0 && <p className="sub">ありません</p>}
          <div style={{ maxHeight: 280, overflowY: 'auto' }}>
            {sorted.map((d) => (
              <button
                key={d.id}
                type="button"
                className="pick"
                style={{ width: '100%', background: '#fff' }}
                onClick={() => onPick(d)}
              >
                <span>{d.transaction_date ?? '日付なし'}</span>
                <b>{d.amount === null ? '' : yen(d.amount)}</b>
                {d.amount === amount && <span className="tag ac">金額が一致</span>}
                <span className="grow" />
                <span className="sub sm">
                  {d.partner_name} {DOCUMENT_KINDS[d.kind]} {d.file_name}
                </span>
              </button>
            ))}
          </div>
          <div className="row end" style={{ marginTop: 14 }}>
            <button type="button" className="btn" onClick={onClose}>
              やめる
            </button>
          </div>
        </>
      )}
    </Dialog>
  )
}
