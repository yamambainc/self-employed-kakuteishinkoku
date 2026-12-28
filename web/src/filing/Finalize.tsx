import { useState } from 'react'
import { Link } from 'react-router'

import { filingApi, toApiError, unwrap, type FilingSchemas } from '../api/client'
import {
  useEtaxCheck,
  type EtaxKind,
  useFinalizationCheck,
  useReports,
  useTranscription,
  type ClosingState,
  type Report,
} from '../api/filing-hooks'
import { useCommand } from '../api/hooks'
import { BackupNotice } from '../components/BackupNotice'
import { ReasonDialog } from '../components/Reason'
import { Dialog, ErrorNote, Loading } from '../components/ui'
import { dateOf } from '../format'
import { isLatest, STATUS_NAMES, useFiling } from './context'

const YEAR = '/api/filing/v1/filing-years/{year}'
const STATUS = {
  OK: ['ok', '問題なし'],
  NOTICE: ['wa', '確定できる'],
  BLOCKER: ['bad', '確定できない'],
} as const

export function FinalizeTab() {
  const { isOpen } = useFiling()
  return (
    <>
      {isOpen ? <Checks /> : <Finalized />}
      <Documents />
    </>
  )
}

function Checks() {
  const { year } = useFiling()
  const { data, error } = useFinalizationCheck(year.year, true)
  const [showAll, setShowAll] = useState(false)
  const [accepted, setAccepted] = useState<string[]>([])
  const finalize = useCommand((acknowledged: string[], key) =>
    unwrap(
      filingApi.POST(`${YEAR}/finalize`, {
        params: { path: { year: year.year }, header: key },
        body: { acknowledged },
      }),
    ),
  )
  const blockers = data?.items.filter((x) => x.status === 'BLOCKER').length ?? 0
  const passed = data?.items.filter((x) => x.status === 'OK').length ?? 0
  const shown = data?.items.filter((x) => showAll || x.status !== 'OK') ?? []
  const needed = data?.acknowledgements ?? []
  const isReady = data?.can_finalize && needed.every((x) => accepted.includes(x.code))
  return (
    <section aria-label="確定の前の検査">
      <h2 style={{ marginTop: 0 }}>確定の前の検査</h2>
      <ErrorNote error={error} />
      {!data && !error && <Loading />}
      {blockers > 0 && (
        <div className="note wa" role="status">
          確定できない条件が {blockers} 件残っています。
        </div>
      )}
      {data && (
        <>
          <table>
            <tbody>
              {shown.map((x, i) => (
                <tr key={x.code + String(i)}>
                  <td style={{ width: 200 }}>{x.name}</td>
                  <td>
                    {x.message} {x.link && <Link to={x.link}>確認する</Link>}
                  </td>
                  <td className="n" style={{ width: 120 }}>
                    <span className={`tag ${STATUS[x.status][0]}`}>{STATUS[x.status][1]}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p>
            <button type="button" className="link sm" onClick={() => setShowAll(!showAll)}>
              {showAll ? '問題の無いものを隠す' : `問題の無かった ${passed} 件も示す`}
            </button>
          </p>
          {needed.map((x) => (
            <div key={x.code} className="note wa">
              <b>{x.name}：</b>
              {x.message} {x.link && <Link to={x.link}>開く</Link>}
              <br />
              <label className="plain">
                <input
                  type="checkbox"
                  checked={accepted.includes(x.code)}
                  onChange={(e) =>
                    setAccepted(
                      e.target.checked
                        ? [...accepted, x.code]
                        : accepted.filter((code) => code !== x.code),
                    )
                  }
                />
                確かめたうえで、このまま確定する
              </label>
            </div>
          ))}
        </>
      )}
      <div className="row" style={{ marginTop: 16 }}>
        <button
          type="button"
          className="btn pri"
          disabled={!isReady || finalize.isPending}
          onClick={() => finalize.mutate(accepted)}
        >
          申告を確定する
        </button>
        <span className="sub" role="status">
          {finalize.isPending
            ? '確定して、控えとバックアップを保存しています。'
            : '確定すると、申告情報と計算の結果を固定し、書類の控えを保存します。税務署への提出はしません。'}
        </span>
      </div>
      <ErrorNote error={finalize.error} />
    </section>
  )
}

function Finalized() {
  const { year, status } = useFiling()
  const { data } = useReports(year.year)
  const [asking, setAsking] = useState(false)
  const undo = useCommand((reason: string, key) =>
    unwrap(
      filingApi.POST(`${YEAR}/unfinalize`, {
        params: { path: { year: year.year }, header: key },
        body: { reason },
      }),
    ),
  )
  const [tone, name] = STATUS_NAMES[status?.status ?? 'UNKNOWN']
  return (
    <>
      <div className="row">
        <span className={`tag ${tone}`}>決算 {name}</span>
        <span className="tag ok">確認 すべて回答</span>
        {data && (
          <span className={`tag ${data.blocked.length === 0 ? 'ok' : 'bad'}`}>
            検算 {data.blocked.length === 0 ? '一致' : '不一致'}
          </span>
        )}
        <span className="sub">{data?.finalized_at && `${dateOf(data.finalized_at)} に確定`}</span>
        <span className="grow" />
        <button type="button" className="btn" onClick={() => setAsking(true)}>
          確定を解除
        </button>
      </div>
      {status && !isLatest(status.status) && status.status !== 'UNKNOWN' && (
        <div className="note wa">
          <b>確定した後に、決算が変わりました。</b>
          申告の書類を作り直す必要があります。確定を解除して、決算を取り込み直してください。
        </div>
      )}
      {data?.finalized_at && (
        <BackupNotice service="filing" after={data.finalized_at} event="確定した" />
      )}
      {asking && (
        <ReasonDialog
          title="確定を解除する"
          text="申告情報を直せるようになります。保存した控えは残りますが、書類は作り直す必要があります。"
          submit="解除する"
          label="解除の理由（必須）"
          pending={undo.isPending}
          error={undo.error}
          onClose={() => setAsking(false)}
          onSubmit={(reason) => undo.mutate(reason)}
        />
      )}
    </>
  )
}

function Documents() {
  const { year, status, isOpen } = useFiling()
  const { data, error } = useReports(year.year)
  const [viewing, setViewing] = useState<Report | null>(null)
  const [accepted, setAccepted] = useState(false)
  const save = useCommand((_: null) =>
    unwrap(filingApi.POST(`${YEAR}/reports`, { params: { path: { year: year.year } } })),
  )
  if (error) return <ErrorNote error={error} />
  if (!data) return <Loading />
  // 古い決算で作った書類は、確かめてからだけ開く
  const isOutdated = !isOpen && !!status && !isLatest(status.status) && status.status !== 'UNKNOWN'
  const acknowledged: ClosingState | null = isOutdated && accepted ? status.status : null
  const isUsable = data.blocked.length === 0 && (!isOutdated || accepted)
  const tax = data.consumption_tax
  const isMissing =
    data.state === 'FINAL' &&
    (data.reports.some((x) => !x.document_id) ||
      (!!tax && tax.blocked.length === 0 && !tax.document_id))
  const pdf = (report: Report) =>
    `/api/filing/v1/filing-years/${year.year}/reports/${report}.pdf` +
    (acknowledged ? `?acknowledged_closing_status=${acknowledged}` : '')
  return (
    <section aria-label="所得税の書類">
      <h2>所得税の書類{isOpen && '（確認用）'}</h2>
      {data.blocked.map((x) => (
        <div key={x.message} className="note wa">
          書類を出力できません。{x.message}{' '}
          <Link to={`/filing/years/${year.year}?tab=inputs`}>申告情報を開く</Link>
        </div>
      ))}
      {isOutdated && (
        <div className="note wa">
          <label className="plain">
            <input
              type="checkbox"
              checked={accepted}
              onChange={(e) => setAccepted(e.target.checked)}
            />
            古い決算で作った書類であることを確かめて、開く
          </label>
        </div>
      )}
      {isMissing && (
        <div className="note wa">
          <b>控えを、すべては保存できていません。</b>確定は有効です。保存し直してください。{' '}
          <button
            type="button"
            className="btn s"
            disabled={save.isPending}
            onClick={() => save.mutate(null)}
          >
            控えを保存する
          </button>
          <ErrorNote error={save.error} />
        </div>
      )}
      <table>
        <tbody>
          {data.reports.map((x) => (
            <tr key={x.report}>
              <td>{x.name}</td>
              <td className="n">
                <button
                  type="button"
                  className="btn s"
                  aria-label={`${x.name}の転記の一覧`}
                  disabled={!isUsable}
                  onClick={() => setViewing(x.report)}
                >
                  転記の一覧
                </button>{' '}
                {isUsable && (isOpen || x.document_id) ? (
                  <a
                    className="btn s"
                    aria-label={`${x.name}の控え`}
                    href={pdf(x.report)}
                    target="_blank"
                    rel="noreferrer"
                  >
                    控え (PDF)
                  </a>
                ) : (
                  <button type="button" className="btn s" aria-label={`${x.name}の控え`} disabled>
                    控え (PDF)
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {data.not_made.length > 0 && (
        <div className="note wa">
          <b>このツールでは作らない書類</b>
          があります。e-Tax ソフトなどで、別に用意してください。
          <ul>
            {data.not_made.map((x) => (
              <li key={x.name}>
                {x.name}（{x.reason}）
              </li>
            ))}
          </ul>
        </div>
      )}
      <p className="sub">
        控えは手元に残すためのもので、提出には使えません。
        {!data.consumption_tax && '消費税は免税なので、消費税の書類はありません。'}
      </p>
      {data.blocked.length === 0 && (
        <EtaxData
          kind="income-tax"
          saved={data.etax}
          isUsable={isUsable}
          canSave={!isOpen}
          acknowledged={acknowledged}
        />
      )}
      {data.consumption_tax && (
        <ConsumptionTaxReturn
          found={data.consumption_tax}
          href={pdf('consumption-tax-return')}
          canOpen={!isOutdated || accepted}
          acknowledged={acknowledged}
          onView={() => setViewing('consumption-tax-return')}
        />
      )}
      {viewing && (
        <TranscriptionDialog
          report={viewing}
          acknowledged={acknowledged}
          onClose={() => setViewing(null)}
        />
      )}
    </section>
  )
}

/** 消費税の申告書と付表。申告の確定を待たずに、確定した決算から作れる。 */
function ConsumptionTaxReturn({
  found,
  href,
  canOpen,
  acknowledged,
  onView,
}: {
  found: FilingSchemas['ConsumptionTaxReport']
  href: string
  canOpen: boolean
  acknowledged: ClosingState | null
  onView: () => void
}) {
  const { year, status, isOpen } = useFiling()
  const isFinal = !isOpen || (!!status && isLatest(status.status))
  const isUsable = canOpen && found.blocked.length === 0
  // 申告を確定した年分では、保存した控えを開く
  const hasCopy = isUsable && (isOpen || !!found.document_id)
  return (
    <section aria-label="消費税の書類">
      <h2>消費税の書類{!isFinal && '（確認用）'}</h2>
      {found.blocked.map((x) => (
        <div key={x.message} className="note wa">
          消費税の申告書を作れません。{x.message}
        </div>
      ))}
      {found.notices.map((x) => (
        <div key={x} className="note wa">
          {x}。
        </div>
      ))}
      {found.not_made.map((x) => (
        <div key={x.name} className="note wa">
          <b>{x.name}</b>
          は、このツールでは作りません。e-Tax ソフトなどで、別に用意してください（{x.reason}）。
        </div>
      ))}
      <table>
        <tbody>
          <tr>
            <td>{found.name}</td>
            <td className="n">
              <button
                type="button"
                className="btn s"
                aria-label={`${found.name}の転記の一覧`}
                disabled={!isUsable}
                onClick={onView}
              >
                転記の一覧
              </button>{' '}
              {hasCopy ? (
                <a
                  className="btn s"
                  aria-label={`${found.name}の控え`}
                  href={href}
                  target="_blank"
                  rel="noreferrer"
                >
                  控え (PDF)
                </a>
              ) : (
                <button type="button" className="btn s" aria-label={`${found.name}の控え`} disabled>
                  控え (PDF)
                </button>
              )}
            </td>
          </tr>
        </tbody>
      </table>
      <p className="sub">
        {year.year} 年分の消費税の申告書は、所得税とは別に出します。金額は、取り込んだ決算の値です。
      </p>
      {found.blocked.length === 0 && (
        <EtaxData
          kind="consumption-tax"
          saved={found.etax}
          isUsable={isUsable}
          canSave={isFinal}
          acknowledged={acknowledged}
        />
      )}
    </section>
  )
}

/** e-Tax のデータ（.xtx）。確定の前は、作れるかだけを確かめる。 */
function EtaxData({
  kind,
  saved,
  isUsable,
  canSave,
  acknowledged,
}: {
  kind: EtaxKind
  saved: FilingSchemas['EtaxStatus'] | null
  isUsable: boolean
  /** データを作って保存できる状態か。所得税は、申告を確定した後だけ。 */
  canSave: boolean
  acknowledged: ClosingState | null
}) {
  const { year, isOpen } = useFiling()
  const { data, error } = useEtaxCheck(year.year, kind)
  const path = { year: year.year, kind }
  const isIncome = kind === 'income-tax'
  const title = isIncome ? 'e-Tax のデータ' : '消費税の e-Tax のデータ'
  const save = useCommand((_: null) =>
    unwrap(filingApi.POST(`${YEAR}/etax-data/{kind}`, { params: { path } })),
  )
  const problem = error && toApiError(error).body
  const command =
    problem?.code === 'schema_not_installed' && typeof problem.command === 'string'
      ? problem.command
      : null
  // 確定したときの保存に失敗したか、スキーマを後から取り込んだとき。作れない理由は、別に示す
  const isMissing = !isOpen && canSave && !!data?.can_export && !saved?.document_id
  const isOld = !!data && !!saved?.document_id && !saved.is_current
  const url =
    `/api/filing/v1/filing-years/${year.year}/etax-data/${kind}` +
    (acknowledged ? `?acknowledged_closing_status=${acknowledged}` : '')
  return (
    <section aria-label={title}>
      <h2>{title}</h2>
      <p className="sub">
        {isIncome ? '確定申告書と決算書' : '申告書と付表'}を 1 つにまとめた .xtx
        のファイルです。e-Tax ソフトに組み込んで使います。このツールは、税務署に送信しません。
      </p>
      {command ? (
        <div className="note wa">
          <b>国税庁の公開しているスキーマが要ります。</b>
          次のコマンドで取り込んでから、この画面を開き直してください。約 126 MB
          をダウンロードします。
          <pre>{command}</pre>
          取り込まなくても、転記の一覧と控えは使えます。
        </div>
      ) : (
        <ErrorNote error={error} />
      )}
      {!data && !error && <Loading />}
      {data && data.problems.length > 0 && (
        <div className="note bad" role="alert">
          <b>このままでは、データを作れません。</b>
          <ul>
            {data.problems.map((x) => (
              <li key={(x.field ?? '') + x.message}>
                {x.field && `${x.field}：`}
                {x.message}
              </li>
            ))}
          </ul>
        </div>
      )}
      {data?.can_export && (
        <div className="note in2">
          <b>次の項目は、データに入れていません。</b>e-Tax ソフトなどで入力してください。
          <ul>
            {data.empty_fields.map((x) => (
              <li key={x}>{x}</li>
            ))}
          </ul>
          {data.notes.map((x) => (
            <div key={x}>{x}。</div>
          ))}
        </div>
      )}
      {isMissing && (
        <div className="note wa">
          <b>.xtx を、まだ保存していません。</b>確定は有効です。「.xtx を作る」で保存してください。
        </div>
      )}
      {isOld && (
        <div className="note wa">
          保存したデータは、今受け付けている版（{data.procedure_version}
          ）か、今の申告情報と違います。作り直してください。
        </div>
      )}
      <div className="row">
        {saved?.document_id && isUsable && canSave && (
          <a className="btn pri" href={url} download>
            .xtx を出力
          </a>
        )}
        {canSave && !saved?.is_current && (
          <button
            type="button"
            className="btn"
            disabled={!data?.can_export || save.isPending}
            onClick={() => save.mutate(null)}
          >
            {isOld ? '.xtx を作り直す' : '.xtx を作る'}
          </button>
        )}
        {!canSave && data?.can_export && (
          <span className="sub">
            {isIncome
              ? '申告を確定すると、データを作って保存します。'
              : '締めた最新の決算を取り込むと、データを作れます。'}
          </span>
        )}
      </div>
      <ErrorNote error={save.error} />
    </section>
  )
}

/** 欄ごとの値。e-Tax などに写すときに、1 つずつコピーできる。 */
function TranscriptionDialog({
  report,
  acknowledged,
  onClose,
}: {
  report: Report
  acknowledged: ClosingState | null
  onClose: () => void
}) {
  const { year } = useFiling()
  const { data, error } = useTranscription(year.year, report, acknowledged)
  const [showAll, setShowAll] = useState(false)
  const [copied, setCopied] = useState('')
  const copy = async (line: FilingSchemas['Line']) => {
    await navigator.clipboard.writeText(line.copy_text)
    setCopied(line.label)
  }
  return (
    <Dialog title={data ? `転記の一覧：${data.title}` : '転記の一覧'} onClose={onClose} wide>
      <div className="row">
        {data?.state === 'PREVIEW' && <span className="tag wa">確認用</span>}
        <label className="plain">
          <input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} />
          空の欄も示す
        </label>
        <span className="sub" role="status">
          {copied && `「${copied}」をコピーしました`}
        </span>
        <span className="grow" />
        <button type="button" className="btn s" onClick={onClose}>
          閉じる
        </button>
      </div>
      <p className="sub sm">
        申告書の欄ごとの値です。.xtx を使わずに、ほかの画面や用紙に写すときに使います。
      </p>
      <ErrorNote error={error} />
      {!data && !error && <Loading />}
      <div style={{ maxHeight: '65vh', overflowY: 'auto', marginTop: 10 }}>
        {data?.pages.map((page) => (
          <section key={page.title} aria-label={page.title}>
            <h2 style={{ fontSize: 15, marginTop: 14 }}>{page.title}</h2>
            <table>
              <thead>
                <tr>
                  <th style={{ width: 90 }}>項目コード</th>
                  <th>欄</th>
                  <th className="n">値</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {page.lines
                  .filter((x) => showAll || x.text !== '')
                  .map((x) => (
                    <tr key={x.label}>
                      <td className="sub">{x.code}</td>
                      <td>{x.label}</td>
                      <td className="n" style={{ whiteSpace: 'normal' }}>
                        {x.text}
                      </td>
                      <td className="n" style={{ width: 80 }}>
                        {x.copy_text !== '' && (
                          <button
                            type="button"
                            className="btn s"
                            aria-label={`${x.label}をコピー`}
                            onClick={() => void copy(x)}
                          >
                            コピー
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </section>
        ))}
      </div>
    </Dialog>
  )
}
