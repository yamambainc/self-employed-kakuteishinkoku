import { useState } from 'react'

import { api, filingApi, unwrap, type Schemas } from '../api/client'
import { useBrokenDocuments, useCommand, type Service } from '../api/hooks'
import { yen } from '../format'
import { takeBackup } from './BackupNotice'
import { Dialog, ErrorNote } from './ui'

type Broken = Schemas['BrokenDocument']

const NAMES = { books: '決算', filing: '申告' }
const REASONS = { MISSING: '保管場所に無い', DAMAGED: '壊れている' }

/** 最後のバックアップに入れられなかった証憑と、直し方。直して取り直すまで出す。 */
export function BrokenDocumentsNotice({ service }: { service: Service }) {
  // 使っていないサービスは止まっていることがあるので、読めなくても知らせない
  const { data } = useBrokenDocuments(service)
  const [asked, setAsked] = useState<Broken | null>(null)
  const lost = useCommand((id: string) => {
    const options = { params: { path: { document_id: id } } }
    return service === 'books'
      ? unwrap(api.POST('/api/books/v1/backups/broken-documents/{document_id}/lost', options))
      : unwrap(
          filingApi.POST('/api/filing/v1/backups/broken-documents/{document_id}/lost', options),
        )
  })
  const take = useCommand((_: null) => takeBackup(service))
  const items = data ?? []
  if (items.length === 0) return null
  const label = `${NAMES[service]}の、バックアップに入っていない証憑`
  return (
    <section className="note bad" aria-label={label} style={{ margin: '10px 20px' }}>
      <b>
        {NAMES[service]}のバックアップに、証憑 {items.length} 件が入っていません。
      </b>
      ほかの証憑と帳簿は、保存できています。
      <ul>
        {items.map((x) => (
          <li key={x.document_id}>
            {describe(x)}：
            {x.is_repaired ? (
              '直りました。バックアップを取り直してください。'
            ) : (
              <>
                {REASONS[x.reason]}。登録したときと同じファイルがあれば、下で選ぶと直ります。{' '}
                <button
                  type="button"
                  className="btn s"
                  disabled={lost.isPending}
                  onClick={() => {
                    setAsked(x)
                  }}
                >
                  元のファイルが無いことを確かめた
                </button>
              </>
            )}
          </li>
        ))}
      </ul>
      {items.some((x) => !x.is_repaired) && <RepairFile service={service} />}
      {items.some((x) => x.is_repaired) && (
        <button
          type="button"
          className="btn s"
          disabled={take.isPending}
          onClick={() => take.mutate(null)}
        >
          {take.isPending ? '保存しています' : `${NAMES[service]}のバックアップを取り直す`}
        </button>
      )}
      {asked && (
        <Dialog
          title="ファイルが無いことを記録しますか"
          onClose={() => {
            setAsked(null)
          }}
        >
          <p>{describe(asked)}</p>
          <p>
            手元にも、ダウンロードした ZIP
            などの控えにも無いことを確かめてください。記録すると、知らせを止めます。証憑の登録と、仕訳などとの結び付きは、そのまま残ります。後でファイルが見つかれば、戻せます。
          </p>
          <div className="row end" style={{ marginTop: 14 }}>
            <button
              type="button"
              className="btn"
              onClick={() => {
                setAsked(null)
              }}
            >
              やめる
            </button>
            <button
              type="button"
              className="btn pri"
              onClick={() => {
                setAsked(null)
                lost.mutate(asked.document_id)
              }}
            >
              記録する
            </button>
          </div>
        </Dialog>
      )}
      <ErrorNote error={lost.error ?? take.error} />
    </section>
  )
}

const describe = (x: Broken) =>
  [
    x.label,
    x.transaction_date,
    x.counterparty,
    x.amount !== null && `${yen(x.amount)} 円`,
    x.file_name,
  ]
    .filter(Boolean)
    .join('、')

/** 登録したときと同じファイルを選んで、壊れた証憑を直す。どの証憑かは、内容から決まる。 */
export function RepairFile({ service }: { service: Service }) {
  const repair = useCommand((file: File) => {
    const options = {
      // openapi-typescript は、ファイルを文字列の型にする
      body: { file: file as unknown as string },
      bodySerializer: () => {
        const form = new FormData()
        form.append('file', file)
        return form
      },
    }
    return service === 'books'
      ? unwrap(api.POST('/api/books/v1/backups/broken-documents', options))
      : unwrap(filingApi.POST('/api/filing/v1/backups/broken-documents', options))
  })
  return (
    <>
      <label className="row">
        同じファイルを選ぶ
        <input
          type="file"
          disabled={repair.isPending}
          onChange={(e) => {
            const file = e.target.files?.[0]
            e.target.value = ''
            if (file) repair.mutate(file)
          }}
        />
      </label>
      {repair.isSuccess && <p role="status">ファイルを戻しました。</p>}
      <ErrorNote error={repair.error} />
    </>
  )
}
