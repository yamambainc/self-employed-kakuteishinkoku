import { api, unwrap } from '../api/client'
import { useBackups, useCommand } from '../api/hooks'
import { Dialog, ErrorNote, Loading } from '../components/ui'
import { dateTime } from '../format'

const size = (bytes: number) =>
  bytes < 1_000_000 ? `${Math.ceil(bytes / 1000)} KB` : `${(bytes / 1_000_000).toFixed(1)} MB`

export function BackupDialog({ onClose }: { onClose: () => void }) {
  const { data } = useBackups(true)
  const create = useCommand((input: Record<string, never>) =>
    unwrap(api.POST('/api/books/v1/backups', { body: input })),
  )
  return (
    <Dialog title="バックアップ" onClose={onClose}>
      <p>帳簿と証憑を、このツールを置いた場所の backup フォルダに保存します。</p>
      <div className="note wa">
        バックアップは暗号化されません。名前や金額がそのまま入るので、保管場所に注意してください。帳簿の保存期間の間は、バックアップも残してください。
      </div>
      <ErrorNote error={create.error} />
      {create.data && (
        <div className="note in2" role="status">
          保存しました：{create.data.name}
          {create.data.problems.length > 0 && '（データの検査で誤りが見つかっています）'}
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
              {data.map((b) => (
                <tr key={b.name}>
                  <td>{b.name}</td>
                  <td>{dateTime(b.created_at)}</td>
                  <td>{b.has_objects ? '帳簿と証憑' : '帳簿だけ'}</td>
                  <td className="n">{size(b.byte_size)}</td>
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
