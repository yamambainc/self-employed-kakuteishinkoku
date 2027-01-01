import { useEffect, useRef, useState } from 'react'

import { isPdf, readPdf } from './read'
import type { Found } from './receipt'

const NOTHING: Found = { days: [], amounts: [] }

/**
 * PDF から読んだ候補。読み終わるまでは、候補の無い結果を返す。
 *
 * isSettled になった後に読み終わっても、使わない。利用者が確かめた値を、後から変えないため。
 */
export function usePdf(file: File, isSettled: boolean): { found: Found; isReading: boolean } {
  const [found, setFound] = useState<Found | null>(null)
  const settled = useRef(isSettled)
  useEffect(() => {
    settled.current = isSettled
  }, [isSettled])
  useEffect(() => {
    if (!isPdf(file)) return
    const abort = new AbortController()
    void readPdf(file, abort.signal).then((result) => {
      if (!abort.signal.aborted) setFound(settled.current ? NOTHING : result)
    })
    return () => abort.abort()
  }, [file])
  return { found: found ?? NOTHING, isReading: isPdf(file) && found === null }
}

/** 登録する前の PDF を、別のタブで開く。 */
export function openPdf(file: File) {
  // ファイルの申告した種類を使わず、PDF としてだけ開く
  const url = URL.createObjectURL(file.slice(0, file.size, 'application/pdf'))
  window.open(url, '_blank', 'noopener')
  setTimeout(() => URL.revokeObjectURL(url), 60_000)
}
