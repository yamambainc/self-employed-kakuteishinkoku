import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import { api, unwrap, type Schemas } from '../api/client'
import { useCommand, useDocuments, useReload, useTransactions } from '../api/hooks'
import { DocumentForm } from '../components/DocumentForm'
import { EntryCandidates } from '../components/EntryCandidates'
import { PartnerSelect } from '../components/selects'
import { DateRange, Dialog, ErrorNote, Field, Loading } from '../components/ui'
import { RepairFile } from '../components/BrokenDocuments'
import {
  addDays,
  dateTime,
  DOCUMENT_KINDS,
  parseYen,
  readable,
  RECEIVED_AS,
  signed,
  yen,
} from '../format'

type Document = Schemas['Document']

export function DocumentsPage() {
  const [params, setParams] = useSearchParams()
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [min, setMin] = useState('')
  const [max, setMax] = useState('')
  const [partner, setPartner] = useState('')
  const [show, setShow] = useState<'all' | 'unlinked' | 'voided'>('all')
  const [files, setFiles] = useState<File[]>([])
  const low = parseYen(min)
  const high = parseYen(max)
  const { data, error } = useDocuments({
    ...(from && { from }),
    ...(to && { to }),
    ...(low !== null && { min_amount: low }),
    ...(high !== null && { max_amount: high }),
    ...(partner && { partner_id: partner }),
    ...(show === 'unlinked' && { linked: false }),
    voided: show === 'voided',
  })
  const items = data?.items ?? []
  const current = items.find((d) => d.id === params.get('id')) ?? items[0]
  const select = (id: string) => setParams({ id }, { replace: true })
  const file = files[0]
  const next = () => setFiles(files.slice(1))

  return (
    <>
      <div className="row">
        <h1>証憑</h1>
        <span className="grow" />
        <label className="btn pri">
          ファイルを登録
          <input
            type="file"
            multiple
            hidden
            data-testid="document-files"
            onChange={(e) => {
              setFiles([...(e.target.files ?? [])])
              e.target.value = ''
            }}
          />
        </label>
      </div>
      <div className="row" style={{ marginBottom: 14 }}>
        <DateRange
          label="取引日"
          from={from}
          to={to}
          onChange={(a, b) => {
            setFrom(a)
            setTo(b)
          }}
        />
        <span className="lb">金額</span>
        <input
          className="in num"
          style={{ width: 80 }}
          aria-label="金額の下限"
          value={min}
          onChange={(e) => setMin(e.target.value)}
        />
        <span className="sub">〜</span>
        <input
          className="in num"
          style={{ width: 80 }}
          aria-label="金額の上限"
          value={max}
          onChange={(e) => setMax(e.target.value)}
        />
        <PartnerSelect
          label="取引先"
          empty="取引先: すべて"
          value={partner}
          onChange={setPartner}
        />
        <select
          className="in"
          aria-label="表示する証憑"
          value={show}
          onChange={(e) => setShow(e.target.value as typeof show)}
        >
          <option value="all">すべて</option>
          <option value="unlinked">仕訳に結び付いていない</option>
          <option value="voided">無効にした</option>
        </select>
      </div>
      <ErrorNote error={error} />
      {!data && !error && <Loading />}
      {data && items.length === 0 && <p className="sub">証憑はありません。</p>}
      {current && (
        <div className="split">
          <div className="l wide scroll">
            <table>
              <thead>
                <tr>
                  <th>取引日</th>
                  <th>取引先</th>
                  <th className="n">金額</th>
                  <th>種類</th>
                  <th>受取り方</th>
                  <th>仕訳</th>
                </tr>
              </thead>
              <tbody>
                {items.map((d) => (
                  <tr
                    key={d.id}
                    className={`pick-row ${d.id === current.id ? 'on' : ''}`}
                    aria-current={d.id === current.id}
                    onClick={() => select(d.id)}
                  >
                    <td>
                      <button type="button" className="row-button" onClick={() => select(d.id)}>
                        {d.transaction_date ?? 'なし'}
                      </button>
                    </td>
                    <td>
                      {d.partner_name ?? d.file_name}{' '}
                      {d.has_same_file && <span className="tag wa">同じ内容あり</span>}{' '}
                      {d.file_lost_at && <span className="tag bad">ファイルなし</span>}
                    </td>
                    <td className="n">{d.amount === null ? '' : yen(d.amount)}</td>
                    <td>{DOCUMENT_KINDS[d.kind]}</td>
                    <td>{RECEIVED_AS[d.received_as]}</td>
                    <td>
                      {d.voided_at ? (
                        <span className="tag">無効</span>
                      ) : d.links.length === 0 ? (
                        <span className="tag wa">なし</span>
                      ) : (
                        d.links.map((l) => (
                          <Link key={l.id} to={`/books/journal-entries?id=${l.entry.id}`}>
                            {l.entry.entry_no}{' '}
                          </Link>
                        ))
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="r soft">
            <Preview key={current.id} document={current} />
          </div>
        </div>
      )}
      {file && (
        <Dialog
          title={files.length > 1 ? `証憑を登録（残り ${files.length} 件）` : '証憑を登録'}
          wide
          onClose={() => setFiles([])}
        >
          <DocumentForm
            key={`${file.name}-${files.length}`}
            file={file}
            canLink
            onDone={(d) => {
              select(d.id)
              next()
            }}
            onCancel={next}
          />
        </Dialog>
      )}
    </>
  )
}

function Preview({ document: d }: { document: Document }) {
  const [mode, setMode] = useState<'edit' | 'void' | 'link' | null>(null)
  const url = `/api/books/v1/documents/${d.id}/content`
  const unlink = useCommand((link_id: string) =>
    unwrap(
      api.DELETE('/api/books/v1/documents/{document_id}/links/{link_id}', {
        params: { path: { document_id: d.id, link_id } },
      }),
    ),
  )
  const editable = !d.voided_at && d.kind !== 'GENERATED'
  return (
    <>
      <div className="row" style={{ marginBottom: 10 }}>
        <b>{d.file_name}</b>
        <span className="grow" />
        <a className="btn s" href={url} download={d.file_name}>
          ダウンロード
        </a>
      </div>
      {d.file_lost_at ? (
        <div className="note wa">
          <b>ファイルがありません。</b>
          {dateTime(d.file_lost_at)}{' '}
          に、元のファイルも無いことを確かめています。見つかれば、ここで選ぶと戻ります。
          <RepairFile service="books" />
        </div>
      ) : d.can_preview ? (
        d.media_type === 'application/pdf' ? (
          <iframe className="preview" title={d.file_name} src={url} />
        ) : (
          <img className="preview" alt={d.file_name} src={url} />
        )
      ) : (
        <p className="sub">この種類のファイルは、画面では表示できません。</p>
      )}
      {d.has_same_file && (
        <div className="note wa">
          同じ内容のファイルを、ほかにも登録しています。二重に登録したものは、無効にしてください。
        </div>
      )}
      {d.voided_at && <div className="note wa">無効にした理由: {d.void_reason}</div>}
      {d.links.map((l) => (
        <p key={l.id}>
          <Link to={`/books/journal-entries?id=${l.entry.id}`}>
            仕訳 {l.entry.entry_no}　{l.entry_date}　{l.description}
          </Link>{' '}
          <button
            type="button"
            className="link sm"
            disabled={unlink.isPending}
            onClick={() => unlink.mutate(l.id)}
          >
            結び付けを外す
          </button>
        </p>
      ))}
      <ErrorNote error={unlink.error} />
      {editable && (
        <div className="row" style={{ marginTop: 12 }}>
          <button type="button" className="btn s" onClick={() => setMode('link')}>
            仕訳に結び付ける
          </button>
          <button type="button" className="btn s" onClick={() => setMode('edit')}>
            検索項目を直す
          </button>
          <button
            type="button"
            className="btn s"
            disabled={d.links.length > 0}
            onClick={() => setMode('void')}
          >
            無効にする
          </button>
        </div>
      )}
      {mode === 'edit' && <EditDialog document={d} onClose={() => setMode(null)} />}
      {mode === 'void' && <VoidDialog document={d} onClose={() => setMode(null)} />}
      {mode === 'link' && <LinkDialog document={d} onClose={() => setMode(null)} />}
    </>
  )
}

function EditDialog({ document: d, onClose }: { document: Document; onClose: () => void }) {
  const [day, setDay] = useState(d.transaction_date ?? '')
  const [amount, setAmount] = useState(d.amount === null ? '' : yen(d.amount))
  const [partner, setPartner] = useState(d.partner_id ?? '')
  const save = useCommand((body: Schemas['DocumentPatch']) =>
    unwrap(
      api.PATCH('/api/books/v1/documents/{document_id}', {
        params: { path: { document_id: d.id } },
        body,
      }),
    ),
  )
  return (
    <Dialog title="検索項目を直す" onClose={onClose}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate(
            {
              transaction_date: day || null,
              amount: parseYen(amount),
              partner_id: partner || null,
            },
            { onSuccess: onClose },
          )
        }}
      >
        <div className="row">
          <Field label="取引日">
            <input
              type="date"
              className="in"
              value={day}
              onChange={(e) => setDay(e.target.value)}
            />
          </Field>
          <Field label="金額">
            <input className="in num" value={amount} onChange={(e) => setAmount(e.target.value)} />
          </Field>
          <Field label="取引先">
            <PartnerSelect label="取引先" value={partner} onChange={setPartner} />
          </Field>
        </div>
        <ErrorNote error={save.error} />
        <div className="row end" style={{ marginTop: 14 }}>
          <button type="button" className="btn" onClick={onClose}>
            やめる
          </button>
          <button type="submit" className="btn pri" disabled={save.isPending}>
            保存する
          </button>
        </div>
      </form>
    </Dialog>
  )
}

function VoidDialog({ document: d, onClose }: { document: Document; onClose: () => void }) {
  const [reason, setReason] = useState('')
  const save = useCommand((body: Schemas['VoidInput'], key) =>
    unwrap(
      api.POST('/api/books/v1/documents/{document_id}/void', {
        params: { path: { document_id: d.id }, header: key },
        body,
      }),
    ),
  )
  return (
    <Dialog title="証憑を無効にする" onClose={onClose}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate({ reason: reason.trim() }, { onSuccess: onClose })
        }}
      >
        <p>
          「{d.file_name}」を一覧から外します。ファイルは残ります。無効にした後は、元に戻せません。
        </p>
        <Field label="理由（必須）">
          <input
            className="in"
            required
            maxLength={200}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </Field>
        <ErrorNote error={save.error} />
        <div className="row end" style={{ marginTop: 14 }}>
          <button type="button" className="btn" onClick={onClose}>
            やめる
          </button>
          <button type="submit" className="btn pri" disabled={!reason.trim() || save.isPending}>
            無効にする
          </button>
        </div>
      </form>
    </Dialog>
  )
}

/** 仕訳を候補から選んで結び付ける。まだ仕訳が無ければ、未仕訳の取引から仕訳に進む。 */
function LinkDialog({ document: d, onClose }: { document: Document; onClose: () => void }) {
  const [entry, setEntry] = useState<Schemas['JournalEntry'] | null>(null)
  const day = d.transaction_date
  const amount = d.amount
  const reload = useReload()
  const canFind = day !== null && amount !== null
  const { data, error } = useTransactions(
    {
      status: 'unposted',
      ...(day && { from: addDays(day, -7), to: addDays(day, 14) }),
      ...(amount !== null && { min_amount: amount, max_amount: amount }),
    },
    canFind,
  )
  const link = useCommand((journal_entry_id: string, key) =>
    unwrap(
      api.POST('/api/books/v1/documents/{document_id}/links', {
        params: { path: { document_id: d.id }, header: key },
        body: { journal_entry_id },
      }),
    ),
  )
  return (
    <Dialog title="仕訳に結び付ける" wide onClose={onClose}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          // 失敗したら、ほかの画面で取り消された仕訳を、候補から外す
          if (entry) link.mutate(entry.id, { onSuccess: onClose, onError: reload })
        }}
      >
        <p>
          <b>{d.file_name}</b>　{day}　{amount !== null && yen(amount)}　{d.partner_name}
        </p>
        <EntryCandidates
          day={day ?? ''}
          amount={amount}
          selected={entry}
          onSelect={setEntry}
          exclude={d.links.map((l) => l.entry.id)}
        />
        <ErrorNote error={link.error} />
        {canFind && (
          <section aria-label="未仕訳の取引">
            <h3>金額と日付が近い、未仕訳の取引</h3>
            <ErrorNote error={error} />
            {data?.items.length === 0 && <p className="sub">ありません。</p>}
            {data?.items.map((t) => (
              <div key={t.id} className="pick" style={{ cursor: 'default' }}>
                <span>{t.line_date}</span>
                <b>{yen(signed(t.direction, t.amount))}</b>
                <span className="sub">{readable(t.counterparty) ?? '名前なし'}</span>
                <span className="grow" />
                <Link className="btn s" to={`/books/transactions?id=${t.id}`}>
                  仕訳する
                </Link>
              </div>
            ))}
          </section>
        )}
        <div className="row end" style={{ marginTop: 14 }}>
          <button type="button" className="btn" onClick={onClose}>
            やめる
          </button>
          <button type="submit" className="btn pri" disabled={!entry || link.isPending}>
            結び付ける
          </button>
        </div>
      </form>
    </Dialog>
  )
}
