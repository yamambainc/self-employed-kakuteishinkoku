import { useEffect, useRef, useState } from 'react'

import { api, unwrap, type Schemas } from '../api/client'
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

export interface MatchQuery {
  /** 証憑の金額。らしいものから並べる */
  amounts: number[]
  /** 証憑の取引日。分からなければ空 */
  date: string
  /** PDF から読んだ金額か。利用者が入れた金額なら false */
  isRead: boolean
  /** 入力の途中の数では照らさないように、待つ時間（ミリ秒） */
  delay: number
}

/**
 * 証憑の金額と一致する仕訳を探し、結果を onMatch に渡す。query を変えると、前の結果は使わない。
 *
 * サービスに送るのは、日付と金額だけ。
 */
export function useEntryMatch(
  query: MatchQuery | null,
  onMatch: (match: Schemas['DocumentMatch'], query: MatchQuery) => void,
) {
  const notify = useRef(onMatch)
  useEffect(() => {
    notify.current = onMatch
  })
  useEffect(() => {
    if (!query) return
    let isActive = true
    const { amounts, date } = query
    const timer = setTimeout(() => {
      unwrap(
        api.GET('/api/books/v1/journal-entries/document-match', {
          params: { query: { amount: amounts, ...(date && { date }) } },
        }),
      )
        .then((match) => {
          if (isActive) notify.current(match, query)
        })
        // 照らせなくても、利用者は自分で選べる
        .catch(() => undefined)
    }, query.delay)
    return () => {
      isActive = false
      clearTimeout(timer)
    }
  }, [query])
}

/** 登録する前の PDF を、別のタブで開く。 */
export function openPdf(file: File) {
  // ファイルの申告した種類を使わず、PDF としてだけ開く
  const url = URL.createObjectURL(file.slice(0, file.size, 'application/pdf'))
  window.open(url, '_blank', 'noopener')
  setTimeout(() => URL.revokeObjectURL(url), 60_000)
}
