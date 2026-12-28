import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'

import { exportApi, unwrap, type ExportSchemas } from './api/client'
import { useCommand } from './api/hooks'
import { ErrorNote } from './components/ui'
import { yen } from './format'

type Export = ExportSchemas['Export']
type Request = ExportSchemas['ExportInput']

const LABELS = { books: '決算', filing: '申告' }
const REASONS = { MISSING: '保管場所に無い', DAMAGED: '壊れている' }
const ALL: Request = { services: ['books', 'filing'], allowed: [] }

const megabytes = (bytes: number) => `${(bytes / 1_000_000).toFixed(1)} MB`

/** ブラウザのダウンロードを始める。画面は移らない。 */
function download(made: Export) {
  const link = document.createElement('a')
  link.href = `/api/export/v1/exports/${made.id}/download`
  link.download = made.file_name
  link.click()
}

/** 書類とデータの全体を、1 つの ZIP にしてダウンロードする。 */
export function ZipExport() {
  const [request, setRequest] = useState(ALL)
  const create = useCommand(async (input: Request) => {
    setRequest(input)
    const made = await unwrap(exportApi.POST('/api/export/v1/exports', { body: input }))
    if (made.state === 'READY') download(made)
    return made
  })
  const id = create.data?.id
  const status = useQuery({
    queryKey: ['export', id],
    enabled: id !== undefined && !create.isPending,
    queryFn: () =>
      unwrap(
        exportApi.GET('/api/export/v1/exports/{export_id}', {
          params: { path: { export_id: id ?? '' } },
        }),
      ),
    refetchInterval: (query) =>
      ['READY', 'RUNNING'].includes(query.state.data?.state ?? 'READY') ? 1000 : false,
  })
  // export が起動し直すと、状態が消える。前の状態のまま、進行中と示さない
  const made = create.isPending || status.error ? undefined : (status.data ?? create.data)
  // READY のままなら、ブラウザがダウンロードを始めていない。もう一度押せるようにする
  const isBusy = create.isPending || made?.state === 'RUNNING'
  return (
    <section aria-label="ZIP のダウンロード">
      <h2 style={{ fontSize: 15 }}>ZIP でダウンロードする</h2>
      <p>
        領収書、請求書、帳簿、申告書の控え、データベースを、フォルダに分けて 1 つの ZIP
        にします。中の index.csv で、取引日、金額、取引先から探せます。
      </p>
      <div className="note wa">
        ZIP
        は暗号化されません。氏名、取引先、金額がそのまま入ります。パソコンの故障に備えて、外付けのディスクなど、このパソコンとは別の場所に保管してください。
      </div>
      <button
        type="button"
        className="btn pri"
        disabled={isBusy}
        onClick={() => create.mutate(ALL)}
      >
        {isBusy ? 'ZIP を作っています' : 'ZIP をダウンロード'}
      </button>
      <p className="sub sm">
        戻すときは、./restore.sh に ZIP のパスを付けて実行します。--check
        を付けると、壊れていないかだけを確かめます。
      </p>
      <ErrorNote error={create.error ?? status.error} />
      {status.error && (
        <p role="alert">
          ダウンロードが終わったかを確かめられません。ブラウザのダウンロードの一覧で失敗していたら、もう一度出力してください。
        </p>
      )}
      {made && (
        <Progress
          made={made}
          onExclude={() =>
            create.mutate({
              services: made.services.filter((x) => !made.unavailable.includes(x)),
              allowed: [
                ...request.allowed,
                ...made.problems.map(({ service, key }) => ({ service, key })),
              ],
            })
          }
        />
      )}
    </section>
  )
}

function Progress({ made, onExclude }: { made: Export; onExclude: () => void }) {
  if (made.state === 'READY')
    return (
      <p role="status">
        ダウンロードを始めています。始まらないときは、もう一度「ZIP
        をダウンロード」を押してください。
      </p>
    )
  if (made.state === 'RUNNING')
    return (
      <p role="status">
        ダウンロードしています：{megabytes(made.sent_bytes)}（ファイルの合計は約{' '}
        {megabytes(made.byte_size)}）
      </p>
    )
  if (made.state === 'DONE')
    return (
      <div className="note in2" role="status">
        <b>ZIP を渡し終えました：{made.file_name}</b>
        <br />
        保存できたことを、ブラウザのダウンロードの一覧で確かめてください。
        {made.services.length < 2 && (
          <p>
            {made.services.map((x) => LABELS[x]).join('')}
            の分だけです。もう片方は入っていません。
          </p>
        )}
        {made.notes.map((note) => (
          <div key={note}>{note}</div>
        ))}
      </div>
    )
  const canExclude =
    made.unavailable.length < made.services.length &&
    made.unavailable.length + made.problems.length > 0
  return (
    <div className="note bad" role="alert">
      {made.state === 'FAILED' && (
        <p>
          <b>ZIP を作れませんでした。</b>
          {made.reason}。途中までの ZIP は、使わずに消してください。
        </p>
      )}
      {made.unavailable.length > 0 && (
        <p>
          <b>
            {made.unavailable.map((x) => LABELS[x]).join('と')}
            のサービスに接続できません。
          </b>
          このまま出力すると、その分は ZIP に入りません。
        </p>
      )}
      {made.problems.length > 0 && (
        <>
          <b>次の {made.problems.length} 件のファイルを読めません。</b>
          <ul>
            {made.problems.map((x) => (
              <li key={`${x.service}-${x.key}`}>
                {[
                  x.label,
                  x.transaction_date,
                  x.counterparty,
                  x.amount !== null && `${yen(x.amount)} 円`,
                  x.file_name,
                ]
                  .filter(Boolean)
                  .join('、')}
                （{REASONS[x.reason]}）
              </li>
            ))}
          </ul>
          <p>除いて出力すると、除いたことが ZIP の README.txt と index.csv に残ります。</p>
        </>
      )}
      {canExclude && (
        <button type="button" className="btn s" onClick={onExclude}>
          {made.problems.length > 0
            ? 'これらを除いて出力する'
            : `${made.services
                .filter((x) => !made.unavailable.includes(x))
                .map((x) => LABELS[x])
                .join('')}だけで出力する`}
        </button>
      )}
    </div>
  )
}
