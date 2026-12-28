import { toApiError } from './api/client'
import { useBackups, useCommand, useMonthlyBackup, type Service } from './api/hooks'
import { takeBackup } from './components/BackupNotice'
import { RepairFile } from './components/BrokenDocuments'
import { Dialog, Loading } from './components/ui'
import { dateTime } from './format'
import { ZipExport } from './ZipExport'

const size = (bytes: number) =>
  bytes < 1_000_000 ? `${Math.ceil(bytes / 1000)} KB` : `${(bytes / 1_000_000).toFixed(1)} MB`

interface Backup {
  name: string
  created_at: string
  has_objects: boolean
  byte_size: number
  excluded_count: number
}

const SERVICES = [
  ['books', '決算'],
  ['filing', '申告'],
] as const

const excluded = (x: Backup | undefined) => x?.excluded_count ?? 0

type Result = { name: string; hasProblem: boolean } | { error: unknown }

async function take(service: Service, name?: string): Promise<Result> {
  try {
    const saved = await takeBackup(service, name)
    return { name: saved.name, hasProblem: saved.problems.length > 0 }
  } catch (error) {
    return { error }
  }
}

/** 2 つのサービスの分を、続けて取る。片方に失敗しても、もう片方は取る。 */
async function takeBoth(): Promise<Record<Service, Result>> {
  const books = await take('books')
  // 一覧で 1 行に並ぶように、同じ名前にする
  const filing = await take('filing', 'name' in books ? books.name : undefined)
  return { books, filing }
}

export function BackupDialog({ onClose }: { onClose: () => void }) {
  const lists = { books: useBackups('books'), filing: useBackups('filing') }
  const create = useCommand((_: null) => takeBoth())
  const names = new Map<string, Partial<Record<Service, Backup>>>()
  for (const [service] of SERVICES)
    for (const x of lists[service].data ?? [])
      names.set(x.name, { ...names.get(x.name), [service]: x })
  const rows = [...names.entries()].sort(([a], [b]) => b.localeCompare(a))
  const isLoading = SERVICES.some(([service]) => lists[service].isPending)
  return (
    <Dialog title="バックアップ" onClose={onClose}>
      <ZipExport />
      <h2 style={{ fontSize: 15, marginTop: 18 }}>このパソコンに保存する</h2>
      <p>帳簿、申告、証憑を、このツールを置いた場所の backup フォルダに保存します。</p>
      <div className="note wa">
        バックアップは暗号化されません。名前や金額がそのまま入るので、保管場所に注意してください。帳簿の保存期間の間は、バックアップも残してください。
      </div>
      {SERVICES.map(([service, label]) => {
        const result = create.data?.[service]
        if (!result) return null
        return 'error' in result ? (
          <div key={service} className="note bad" role="alert">
            <b>{label}の分は、保存できませんでした。</b>
            {toApiError(result.error).body.title}
          </div>
        ) : (
          <div key={service} className="note in2" role="status">
            {label}の分を保存しました：{result.name}
            {result.hasProblem && '（データの検査で誤りが見つかっています）'}
          </div>
        )
      })}
      <h2 style={{ fontSize: 15, marginTop: 18 }}>毎月の自動のバックアップ</h2>
      <p className="sub">
        起動しているときに、月に 1 回、自動で保存します。名前の最後に monthly が付きます。
      </p>
      {SERVICES.map(([service, label]) => (
        <MonthlyState key={service} service={service} label={label} />
      ))}
      <h2 style={{ fontSize: 15, marginTop: 18 }}>保存したバックアップ</h2>
      {SERVICES.map(
        ([service, label]) =>
          lists[service].error && (
            <div key={service} className="note bad" role="alert">
              <b>{label}のバックアップの一覧を読めません。</b>
              {toApiError(lists[service].error).body.title}
            </div>
          ),
      )}
      {SERVICES.map(
        ([service, label]) =>
          excluded(lists[service].data?.find((x) => x.has_objects)) > 0 && (
            <div key={service} className="note wa">
              {label}
              の最後のバックアップに、入っていない証憑があります。元のファイルが見つかれば、選ぶと戻せます。
              <RepairFile service={service} />
            </div>
          ),
      )}
      {isLoading && <Loading />}
      {!isLoading && rows.length === 0 && !SERVICES.some(([x]) => lists[x].error) && (
        <p className="sub">まだありません</p>
      )}
      {rows.length > 0 && (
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
              {rows.map(([name, { books, filing }]) => (
                <tr key={name}>
                  <td>{name}</td>
                  <td>{dateTime((books ?? filing)?.created_at ?? '')}</td>
                  <td>
                    {[books && '決算', filing && '申告'].filter(Boolean).join('と')}
                    {!(books ?? filing)?.has_objects && '（証憑なし）'}
                    {excluded(books) + excluded(filing) > 0 &&
                      `（証憑 ${excluded(books) + excluded(filing)} 件を除く）`}
                  </td>
                  <td className="n">{size((books?.byte_size ?? 0) + (filing?.byte_size ?? 0))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="sub sm">
        戻すときは、./restore.sh
        にバックアップの名前を付けて実行します。決算と申告は、片方だけでも戻せます。
      </p>
      <div className="row end" style={{ marginTop: 14 }}>
        <button type="button" className="btn" onClick={onClose}>
          閉じる
        </button>
        <button
          type="button"
          className="btn pri"
          disabled={create.isPending}
          onClick={() => create.mutate(null)}
        >
          {create.isPending ? '保存しています' : '今の内容を保存する'}
        </button>
      </div>
    </Dialog>
  )
}

const MONTHLY_STATES = {
  DONE: '保存済み',
  RUNNING: '保存しています',
  WAITING: '1 時間以内に保存します（年分を作るまでは保存しません）',
  FAILED: '保存できていません',
}

function MonthlyState({ service, label }: { service: Service; label: string }) {
  const { data } = useMonthlyBackup(service)
  if (!data) return null
  return (
    <div className="sm">
      {label}の {Number(data.month.slice(5))}月の分：{MONTHLY_STATES[data.state]}
      {data.excluded_count > 0 && `（証憑 ${data.excluded_count} 件を除く）`}
    </div>
  )
}
