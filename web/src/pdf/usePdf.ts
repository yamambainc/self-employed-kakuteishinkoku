import { useEffect, useRef, useState } from 'react'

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

/** 登録する前の PDF を、別のタブで開く。 */
export function openPdf(file: File) {
  // ファイルの申告した種類を使わず、PDF としてだけ開く
  const url = URL.createObjectURL(file.slice(0, file.size, 'application/pdf'))
  window.open(url, '_blank', 'noopener')
  setTimeout(() => URL.revokeObjectURL(url), 60_000)
}
