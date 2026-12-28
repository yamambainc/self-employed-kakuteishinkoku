import { api, filingApi, unwrap } from '../api/client'
import { useBackups, useCommand, type Service } from '../api/hooks'
import { ErrorNote } from './ui'

const NAMES = { books: '決算', filing: '申告' }

/** そのサービスの分だけを、バックアップする。name を省くと、サービスが今の日時から決める。 */
export const takeBackup = (service: Service, name?: string) => {
  const body = name ? { name } : {}
  return service === 'books'
    ? unwrap(api.POST('/api/books/v1/backups', { body }))
    : unwrap(filingApi.POST('/api/filing/v1/backups', { body }))
}

/**
 * 締めや確定の後に、自動のバックアップが取れていないことの知らせ。
 *
 * バックアップの置き場を見て決めるので、画面を開き直しても、取り直すまで出る。
 */
export function BackupNotice({
  service,
  after,
  event,
}: {
  service: Service
  /** 締めた日時か、確定した日時。 */
  after: string
  event: '締めた' | '確定した'
}) {
  const { data, error } = useBackups(service)
  const take = useCommand((_: null) => takeBackup(service))
  if (!data) return error ? <ErrorNote error={error} /> : null
  // 日時は、どちらも同じ桁数の UTC の文字列
  if (data.some((x) => x.has_objects && x.created_at >= after)) return null
  return (
    <div className="note wa" role="alert">
      <b>
        {event}後の、{NAMES[service]}のバックアップがありません。
      </b>
      {event === '締めた' ? '締め' : '確定'}
      は有効です。自動のバックアップに失敗したか、バックアップを別の場所に移しています。取り直してください。{' '}
      <button
        type="button"
        className="btn s"
        disabled={take.isPending}
        onClick={() => take.mutate(null)}
      >
        {take.isPending ? '保存しています' : `${NAMES[service]}のバックアップを取る`}
      </button>
      <ErrorNote error={take.error} />
    </div>
  )
}
