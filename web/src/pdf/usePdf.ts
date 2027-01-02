import { useEffect, useRef, useState } from 'react'

import { api, unwrap, type Schemas } from '../api/client'
import { hasAmount } from '../components/entry'
import { matchEntries, type Match } from './match'
import { isPdf, readPdf } from './read'
import { NOTHING, type Found } from './receipt'

/** PDF から読んだ候補。読み終わるまでは、候補の無い結果を返す。読み終わると、1 回だけ onRead を呼ぶ。 */
export function usePdf(
  file: File,
  onRead: (found: Found) => void,
): { found: Found; isReading: boolean } {
  const [found, setFound] = useState<Found | null>(null)
  const notify = useRef(onRead)
  useEffect(() => {
    notify.current = onRead
  })
  useEffect(() => {
    if (!isPdf(file)) return
    const abort = new AbortController()
    void readPdf(file, abort.signal).then((result) => {
      if (abort.signal.aborted) return
      setFound(result)
      notify.current(result)
    })
    return () => abort.abort()
  }, [file])
  return { found: found ?? NOTHING, isReading: isPdf(file) && found === null }
}

/** 1 回で読む仕訳の上限。API の上限と同じ */
const LIMIT = 50

/**
 * PDF の金額の候補と、額が一致する仕訳を探し、1 つの金額に決まれば onMatch を呼ぶ。
 *
 * サービスに送るのは、読んだ日付と金額だけ。
 */
export function useEntryMatch(
  found: Found,
  isEnabled: boolean,
  onMatch: (match: Match<Schemas['JournalEntry']>) => void,
) {
  const notify = useRef(onMatch)
  useEffect(() => {
    notify.current = onMatch
  })
  useEffect(() => {
    const [date] = found.days.values
    if (!isEnabled || !date || found.amounts.values.length === 0) return
    let isActive = true
    const read = async () => {
      // 前のファイルで証憑が付いた仕訳を使わないように、いつも読み直す
      const amounts = found.amounts.values
      const [years, ...pages] = await Promise.all([
        unwrap(api.GET('/api/books/v1/fiscal-years')),
        ...amounts.map((amount) =>
          unwrap(
            api.GET('/api/books/v1/journal-entries/document-candidates', {
              params: { query: { date, amount, limit: LIMIT } },
            }),
          ),
        ),
      ])
      const closed = years.items.filter((y) => y.state === 'CLOSED').map((y) => y.year)
      const match = matchEntries(
        found,
        pages.flatMap((p) => p.items),
        new Set(closed),
        // 額の同じ仕訳から並ぶので、終わりまで同じ額なら、続きがあるかもしれない
        new Set(
          amounts.filter((a, i) => {
            const items = pages[i]?.items ?? []
            const last = items.at(-1)
            return items.length === LIMIT && last !== undefined && hasAmount(last, a)
          }),
        ),
      )
      if (isActive && match) notify.current(match)
    }
    // 照らせなくても、利用者は今までどおり選べる
    read().catch(() => undefined)
    return () => {
      isActive = false
    }
  }, [found, isEnabled])
}

/** 登録する前の PDF を、別のタブで開く。 */
export function openPdf(file: File) {
  // ファイルの申告した種類を使わず、PDF としてだけ開く
  const url = URL.createObjectURL(file.slice(0, file.size, 'application/pdf'))
  window.open(url, '_blank', 'noopener')
  setTimeout(() => URL.revokeObjectURL(url), 60_000)
}
