import { useQuery } from '@tanstack/react-query'

import { api, ApiError, filingApi, unwrap } from './api/client'
import { useCommand } from './api/hooks'
import { Dialog, ErrorNote, Loading } from './components/ui'
import { dateTime } from './format'

const size = (bytes: number) =>
  bytes < 1_000_000 ? `${Math.ceil(bytes / 1000)} KB` : `${(bytes / 1_000_000).toFixed(1)} MB`

interface Backup {
  name: string
  created_at: string
  has_objects: boolean
  byte_size: number
}

/** サービスが止まっていれば null。 */
async function orNull<T>(call: Promise<T>): Promise<T | null> {
  try {
    return await call
  } catch (error) {
    if (error instanceof ApiError && error.body.status < 500) throw error
    return null
  }
}

/**
 * 2 つのサービスのバックアップを、同じ名前で順に取る。
 *
 * 申告が取り込んだ決算が必ず決算の分に入るように、申告を先に取る。
 */
async function createPair() {
  const filing = await orNull(unwrap(filingApi.POST('/api/filing/v1/backups', { body: {} })))
  const books = await orNull(
    unwrap(api.POST('/api/books/v1/backups', { body: filing ? { name: filing.name } : {} })),
  )
  const saved = [filing, books].filter((x) => x !== null)
  if (saved.length === 0) return null
  return {
    name: saved[0]?.name ?? '',
    missing: filing === null ? '申告' : books === null ? '決算' : null,
    hasProblem: saved.some((x) => x.problems.length > 0),
  }
}

async function readBackups() {
  const [books, filing] = await Promise.all([
    orNull(unwrap(api.GET('/api/books/v1/backups'))),
    orNull(unwrap(filingApi.GET('/api/filing/v1/backups'))),
  ])
  const names = new Map<string, { books?: Backup; filing?: Backup }>()
  for (const b of books?.items ?? []) names.set(b.name, { books: b })
  for (const b of filing?.items ?? []) names.set(b.name, { ...names.get(b.name), filing: b })
  return [...names.entries()].sort(([a], [b]) => b.localeCompare(a))
}

export function BackupDialog({ onClose }: { onClose: () => void }) {
  const { data } = useQuery({ queryKey: ['backups'], queryFn: readBackups })
  const create = useCommand((_: Record<string, never>) => createPair())
  return (
    <Dialog title="バックアップ" onClose={onClose}>
      <p>帳簿、申告、証憑を、このツールを置いた場所の backup フォルダに保存します。</p>
      <div className="note wa">
        バックアップは暗号化されません。名前や金額がそのまま入るので、保管場所に注意してください。帳簿の保存期間の間は、バックアップも残してください。
      </div>
      <ErrorNote error={create.error} />
      {create.isSuccess && !create.data && (
        <div className="note bad" role="alert">
          保存できませんでした。サービスに接続できません。
        </div>
      )}
      {create.data && (
        <div className={`note ${create.data.missing ? 'wa' : 'in2'}`} role="status">
          保存しました：{create.data.name}
          {create.data.missing &&
            `。${create.data.missing}のサービスに接続できないので、${create.data.missing}の分は保存していません`}
          {create.data.hasProblem && '（データの検査で誤りが見つかっています）'}
        </div>
      )}
      <h2 style={{ fontSize: 15, marginTop: 18 }}>保存したバックアップ</h2>
      {!data && <Loading />}
      {data?.length === 0 && <p className="sub">まだありません</p>}
      {data && data.length > 0 && (
        <div style={{ maxHeight: 220, overflowY: 'auto' }}>
          <table>
            <thead>
              <tr>
                <th>名前</th>
                <th>保存した日時</th>
                <th>内容</th>
                <th className="n">大きさ</th>
              </tr>
            </thead>
            <tbody>
              {data.map(([name, { books, filing }]) => (
                <tr key={name}>
                  <td>{name}</td>
                  <td>{dateTime((books ?? filing)?.created_at ?? '')}</td>
                  <td>
                    {[books && '決算', filing && '申告'].filter(Boolean).join('と')}
                    {!(books ?? filing)?.has_objects && '（証憑なし）'}
                  </td>
                  <td className="n">{size((books?.byte_size ?? 0) + (filing?.byte_size ?? 0))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="sub sm">戻すときは、./restore.sh にバックアップの名前を付けて実行します。</p>
      <div className="row end" style={{ marginTop: 14 }}>
        <button type="button" className="btn" onClick={onClose}>
          閉じる
        </button>
        <button
          type="button"
          className="btn pri"
          disabled={create.isPending}
          onClick={() => create.mutate({})}
        >
          {create.isPending ? '保存しています' : '今の内容を保存する'}
        </button>
      </div>
    </Dialog>
  )
}
