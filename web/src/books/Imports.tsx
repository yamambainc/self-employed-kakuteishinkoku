import { useState } from 'react'
import { Link } from 'react-router'

import { api, toApiError, unwrap, type Schemas } from '../api/client'
import { useCommand, useImports, useSources } from '../api/hooks'
import { ErrorNote, Loading } from '../components/ui'
import { dateOf } from '../format'
import { useYear } from '../year'
import { SourceForm, type Detected } from './SourceForm'

const CHECKS = { BALANCE: '残高 一致', COUNT: '件数 一致', TOTAL: '合計 一致' }

interface Input {
  file: File
  format: string
  source_id: string
  dry_run: boolean
}

export function ImportsPage() {
  const { isOpen } = useYear()
  const [file, setFile] = useState<File | null>(null)
  const [format, setFormat] = useState('')
  const [source, setSource] = useState('')
  const [over, setOver] = useState(false)
  const sources = useSources()

  const send = (input: Input, key: { 'idempotency-key': string }) =>
    unwrap(
      api.POST('/api/books/v1/imports', {
        params: { header: key, query: { dry_run: input.dry_run } },
        body: input as unknown as Schemas['Body_createImport'],
        bodySerializer: () => {
          const form = new FormData()
          form.append('file', input.file)
          if (input.format) form.append('format', input.format)
          if (input.source_id) form.append('source_id', input.source_id)
          return form
        },
      }),
    )
  const preview = useCommand(send)
  const confirm = useCommand(send)

  const check = (next: File, options: { format?: string; source?: string } = {}) => {
    const input = {
      file: next,
      format: options.format ?? '',
      source_id: options.source ?? '',
      dry_run: true,
    }
    setFile(next)
    setFormat(input.format)
    setSource(input.source_id)
    confirm.reset()
    preview.mutate(input)
  }
  const clear = () => {
    setFile(null)
    preview.reset()
  }
  const problem = preview.error ? toApiError(preview.error) : null
  const code = problem?.body.code
  const detected = problem?.body.detected as Detected | undefined
  const formats = (problem?.body.formats ?? []) as { code: string; name: string }[]

  return (
    <>
      <h1>取込</h1>
      <div
        className={`row drop ${over ? 'over' : ''}`}
        onDragOver={(e) => {
          e.preventDefault()
          setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault()
          setOver(false)
          const dropped = e.dataTransfer.files[0]
          if (dropped && isOpen) check(dropped)
        }}
      >
        <label className="btn">
          ファイルを選ぶ
          <input
            type="file"
            hidden
            data-testid="import-file"
            disabled={!isOpen}
            onChange={(e) => {
              const chosen = e.target.files?.[0]
              e.target.value = ''
              if (chosen) check(chosen)
            }}
          />
        </label>
        <span className="sub">またはここにドロップ</span>
      </div>

      {confirm.data && (
        <div className="note in2" role="status">
          <b>取り込みました。</b>新しい明細 {confirm.data.new_count} 件、自動の確定{' '}
          {confirm.data.auto_posted_count} 件。
          {confirm.data.before_booking_count > 0 &&
            `${confirm.data.before_booking_count} 件は、取引を作り始める日より前なので仕訳しません。`}{' '}
          <Link to="/books/transactions">未仕訳の取引を見る</Link>
        </div>
      )}

      {file && !confirm.data && (
        <>
          <h2>取込の内容の確認</h2>
          <div className="box">
            {preview.isPending && <p className="sub">ファイルを確かめています</p>}
            {code === 'source_required' && detected ? (
              <SourceForm detected={detected} onDone={(s) => check(file, { source: s.id })} />
            ) : (
              <ErrorNote error={preview.error} />
            )}
            {code === 'source_required' && !detected && (
              <label className="row">
                取込元
                <select
                  className="in"
                  value={source}
                  onChange={(e) => check(file, { format, source: e.target.value })}
                >
                  <option value="">選んでください</option>
                  {sources.data?.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {code === 'ambiguous_format' && (
              <label className="row">
                形式
                <select
                  className="in"
                  value={format}
                  onChange={(e) => check(file, { format: e.target.value })}
                >
                  <option value="">選んでください</option>
                  {formats.map((f) => (
                    <option key={f.code} value={f.code}>
                      {f.name}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {preview.data && <Preview file={file} result={preview.data} />}
            <ErrorNote error={confirm.error} />
            <div className="row end" style={{ marginTop: 14 }}>
              <button type="button" className="btn" onClick={clear}>
                やめる
              </button>
              {preview.data && (
                <button
                  type="button"
                  className="btn pri"
                  disabled={confirm.isPending}
                  onClick={() =>
                    confirm.mutate({ file, format, source_id: source, dry_run: false })
                  }
                >
                  取り込む
                </button>
              )}
            </div>
          </div>
        </>
      )}
      <History />
    </>
  )
}

function Preview({ file, result }: { file: File; result: Schemas['ImportResult'] }) {
  return (
    <dl className="kv">
      <dt>ファイル</dt>
      <dd className="b">{file.name}</dd>
      <dt>形式</dt>
      <dd>{result.format_name}</dd>
      <dt>取込元</dt>
      <dd>{result.source_name}</dd>
      <dt>期間</dt>
      <dd>
        {result.period.from} から {result.period.to}
      </dd>
      <dt>検証</dt>
      <dd className="row">
        {result.checks.map((c) => (
          <span key={c} className="tag ok">
            {CHECKS[c]}
          </span>
        ))}
      </dd>
      <dt>明細</dt>
      <dd>
        <b>新しい {result.new_count} 件</b>　取込済み {result.duplicate_count} 件
        {result.before_booking_count > 0 && (
          <span className="sub">
            　うち {result.before_booking_count} 件は、取引を作り始める日より前なので仕訳しません
          </span>
        )}
      </dd>
      <dt>自動の確定</dt>
      <dd>{result.auto_posted_count} 件</dd>
      {result.missing_periods.length > 0 && (
        <>
          <dt>明細の無い期間</dt>
          <dd>
            {result.missing_periods.map((p) => (
              <div key={p.from}>
                <span className="tag wa">
                  {p.from} から {p.to}
                </span>
              </div>
            ))}
          </dd>
        </>
      )}
    </dl>
  )
}

function History() {
  const { data, error } = useImports()
  return (
    <>
      <h2>取込の履歴</h2>
      <ErrorNote error={error} />
      {!data && !error && <Loading />}
      {data?.items.length === 0 && <p className="sub">まだありません</p>}
      {data && data.items.length > 0 && (
        <table>
          <thead>
            <tr>
              <th>取り込んだ日</th>
              <th>取込元</th>
              <th>期間</th>
              <th className="n">新しい</th>
              <th className="n">取込済み</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {data.items.map((r) => (
              <tr key={r.id}>
                <td>{dateOf(r.imported_at)}</td>
                <td>{r.source_name}</td>
                <td>
                  {r.period.from} 〜 {r.period.to}
                </td>
                <td className="n">{r.new_count}</td>
                <td className="n">{r.duplicate_count}</td>
                <td className="n">
                  <a href={`/api/books/v1/documents/${r.document_id}/content`}>元のファイル</a>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  )
}
