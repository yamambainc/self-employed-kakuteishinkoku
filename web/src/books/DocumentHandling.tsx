import { useState } from 'react'

import { api, unwrap, type Schemas } from '../api/client'
import { useCommand } from '../api/hooks'
import { DocumentPicker } from '../components/DocumentPicker'
import { ReasonDialog } from '../components/Reason'
import { ErrorNote } from '../components/ui'

type Entry = Schemas['JournalEntry']

/** 登録済みか新しいファイルを、仕訳を訂正せずに付ける。 */
export function AttachButton({ entry, disabled }: { entry: Entry; disabled: boolean }) {
  const [picking, setPicking] = useState(false)
  const link = useCommand((id: string, key) =>
    unwrap(
      api.POST('/api/books/v1/documents/{document_id}/links', {
        params: { path: { document_id: id }, header: key },
        body: { journal_entry_id: entry.id },
      }),
    ),
  )
  return (
    <>
      <button
        type="button"
        className="btn s"
        aria-label={`仕訳 ${entry.entry_no} にファイルを付ける`}
        disabled={disabled || link.isPending}
        onClick={() => setPicking(true)}
      >
        ファイルを付ける
      </button>
      <ErrorNote error={link.error} />
      {picking && (
        <DocumentPicker
          date={entry.entry_date}
          amount={entry.amount}
          entry={entry}
          chosen={entry.documents.map((d) => d.id)}
          onClose={() => setPicking(false)}
          onPick={(document) => {
            setPicking(false)
            link.mutate(document.id)
          }}
        />
      )}
    </>
  )
}

/** ファイルの無い経費の扱いを、選んだ仕訳にまとめて付ける。 */
export function HandlingButtons({
  entries,
  disabled,
  onDone,
}: {
  entries: Entry[]
  disabled: boolean
  onDone?: () => void
}) {
  const [asking, setAsking] = useState(false)
  const decide = useCommand((body: Schemas['DocumentHandlingInput'], key) =>
    unwrap(
      api.POST('/api/books/v1/journal-entries/document-handling', {
        params: { header: key },
        body,
      }),
    ),
  )
  const send = (handling: Schemas['DocumentHandlingInput']['handling'], reason?: string) =>
    decide.mutate(
      { entry_ids: entries.map((e) => e.id), handling, ...(reason && { reason }) },
      {
        onSuccess: () => {
          setAsking(false)
          onDone?.()
        },
      },
    )
  const isOff = disabled || entries.length === 0 || decide.isPending
  const has = (status: Entry['document_status']) =>
    entries.some((e) => e.document_status === status)
  const isAll = (status: Entry['document_status']) =>
    entries.length > 0 && entries.every((e) => e.document_status === status)
  return (
    <>
      {!isAll('PAPER') && (
        <button type="button" className="btn s" disabled={isOff} onClick={() => send('PAPER')}>
          紙で保管している
        </button>
      )}
      <button type="button" className="btn s" disabled={isOff} onClick={() => setAsking(true)}>
        {isAll('NONE') ? '理由を変える' : '領収書は無い'}
      </button>
      {(has('PAPER') || has('NONE')) && (
        <button type="button" className="btn s" disabled={isOff} onClick={() => send(null)}>
          決まっていない状態に戻す
        </button>
      )}
      {!asking && <ErrorNote error={decide.error} />}
      {asking && (
        <ReasonDialog
          title={`領収書の無い経費　${entries.length} 件`}
          text="選んだ仕訳のすべてに、同じ理由を付けます。"
          submit="決める"
          label="領収書が無い理由（必須）"
          placeholder="例：自動販売機で購入、口座から引かれた振込手数料"
          pending={decide.isPending}
          error={decide.error}
          onClose={() => setAsking(false)}
          onSubmit={(reason) => send('NONE', reason)}
        />
      )}
    </>
  )
}

/** 仕訳の詳細の、証憑の扱い。 */
export function HandlingState({ entry }: { entry: Entry }) {
  switch (entry.document_status) {
    case 'ATTACHED':
      return null
    case 'NOT_REQUIRED':
      return <span className="faint">なし</span>
    case 'PAPER':
      return <span>紙で保管している</span>
    case 'NONE':
      return <span>領収書は無い（理由: {entry.no_document_reason}）</span>
    case 'UNDECIDED':
      return <span className="tag wa">決まっていない</span>
  }
}

/** 証憑の扱いを決める対象か。 */
export const isWithoutDocument = (entry: Entry): boolean =>
  ['UNDECIDED', 'PAPER', 'NONE'].includes(entry.document_status)

/** 一覧の証憑の列。 */
export function documentMark(entry: Entry): string {
  if (entry.documents.length > 0) return String(entry.documents.length)
  return { ATTACHED: '', NOT_REQUIRED: '', PAPER: '紙', NONE: '無し', UNDECIDED: '決まっていない' }[
    entry.document_status
  ]
}
