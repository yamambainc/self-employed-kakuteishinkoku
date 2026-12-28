import { useMutation } from '@tanstack/react-query'
import { useEffect, useEffectEvent, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router'

import { api, toApiError, unwrap, type Schemas } from '../api/client'
import { toAssetEntry, useAccounts, useCommand, useEntry, useSuggestions } from '../api/hooks'
import { assetCandidates, AssetExplanation, ReviewReason } from '../components/AssetReview'
import { EntryEditor } from '../components/EntryEditor'
import {
  debitFirst,
  INLINE_ERRORS,
  isComplete,
  newLine,
  toAssetDraft,
  toContent,
  type Draft,
} from '../components/entry'
import { IncomeNote } from '../components/IncomeNote'
import { Origins } from '../components/Origins'
import { Dialog, ErrorNote, Loading } from '../components/ui'
import { KINDS, readable, yen } from '../format'
import { useYear } from '../year'
import { EntryLines } from './EntryLines'
import { registerLink } from './Assets'
import { RuleForm } from './RuleForm'

type Transaction = Schemas['Transaction']
type Suggestion = Schemas['Suggestion']

const REASONS = {
  REFUND: '返金',
  TRANSFER: '口座間の移動',
  SETTLEMENT: '売掛金',
  PAYMENT: '未払金などの支払い',
  RULE: '仕訳ルール',
  DOCUMENT: '証憑',
  PARTNER: '取引先',
  HISTORY: '過去の仕訳',
  WORDING: '摘要',
}

/** 口座の行だけを決めた、取引の仕訳の下書き。 */
function blank(t: Transaction): Draft {
  const ledger = t.ledger_lines.map((l) =>
    newLine(l.direction === 'IN' ? 'DEBIT' : 'CREDIT', {
      account: l.account_code,
      amount: yen(l.amount),
      fixed: true,
    }),
  )
  const other = t.is_merged
    ? []
    : [newLine(t.direction === 'IN' ? 'CREDIT' : 'DEBIT', { amount: yen(t.amount) })]
  return {
    date: t.line_date,
    description: t.is_merged ? '口座間の移動' : (readable(t.counterparty ?? t.description) ?? ''),
    lines: debitFirst([...ledger, ...other]),
    documents: [],
  }
}

/** 相手の名前。明細に無ければ、結び付いた利用明細の店名にする。 */
const counterpartyOf = (t: Transaction): string =>
  readable(t.counterparty ?? t.detail_lines.find((l) => l.counterparty)?.counterparty ?? null) ?? ''

/** 候補を見分ける値。読み直して候補が増えても、選んだ候補を指し続けるように、順番を使わない。 */
const keyOf = (s: Suggestion) => s.other_transaction_id ?? JSON.stringify(s)

function fromSuggestion(t: Transaction, s: Suggestion): Draft {
  const base = blank(t)
  const accounts = t.ledger_lines.map((l) => l.account_code)
  const fixed = base.lines.filter((l) => l.fixed)
  const others = s.lines
    .filter((l) => !accounts.includes(l.account_code))
    .map((l) =>
      newLine(l.side, {
        account: l.account_code,
        amount: yen(l.amount),
        partner: l.partner_id ?? '',
        tax: l.tax_category_code ?? '',
        settles: l.settles_line_id ?? '',
        taxDate: l.tax_date ?? '',
        invoice: l.invoice_status ?? '',
      }),
    )
  const empty = base.lines
    .filter((l) => !l.fixed)
    .map((l) => ({ ...l, partner: s.partner_id ?? '' }))
  const name = /証憑「(.*)」/.exec(s.reason_detail)?.[1] ?? '証憑'
  return {
    ...base,
    description: s.description ?? base.description,
    lines: debitFirst([...fixed, ...(others.length > 0 ? others : empty)]),
    documents: s.document_ids.map((id) => ({ id, file_name: name })),
  }
}

export function TransactionTitle({ transaction: t }: { transaction: Transaction }) {
  const line = t.ledger_lines[0]
  return (
    <>
      <div className="row">
        <span className="big">
          {t.line_date}　{t.direction === 'IN' ? '入金' : '出金'} {yen(t.amount)} 円
        </span>
        <span className="grow" />
        <span className="sub sm">
          {t.ledger_lines.map((l) => l.source_name).join(' と ')}　区分:{' '}
          {KINDS[line?.kind_code ?? 'OTHER']}
        </span>
      </div>
      <div className="sub sm">
        取込元のファイル　
        {t.ledger_lines.map((l) => (
          <Origins key={l.id} origins={l.origins} />
        ))}
      </div>
      {t.counterparty && (
        <div className="sub">
          {readable(t.counterparty)}
          {t.description &&
            t.description !== t.counterparty &&
            `　${readable(t.description) ?? ''}`}
        </div>
      )}
      {t.related && (
        <div className="sub sm">
          元の支払い　{t.related.line_date}　{readable(t.related.counterparty)}　
          {yen(t.related.amount)} 円
        </div>
      )}
      {t.detail_lines.map((d) => (
        <DetailLine key={d.id} line={d} />
      ))}
    </>
  )
}

function DetailLine({ line }: { line: Schemas['SourceLine'] }) {
  const unlink = useCommand((id: string, key) =>
    unwrap(
      api.POST('/api/books/v1/source-lines/{line_id}/unlink', {
        params: { path: { line_id: id }, header: key },
      }),
    ),
  )
  return (
    <div className="sub sm">
      利用明細　{line.line_date}　{readable(line.counterparty ?? line.description)}　
      {yen(line.amount)} 円 {line.is_auto_linked && <span className="tag">自動で結び付け</span>}{' '}
      <button
        type="button"
        className="link"
        disabled={unlink.isPending}
        onClick={() => unlink.mutate(line.id)}
      >
        結び付けを取り消す
      </button>
      <div>
        <Origins origins={line.origins} />
      </div>
      <ErrorNote error={unlink.error} />
    </div>
  )
}

interface PostInput {
  body: Schemas['PostingInput']
}

export function PostingPanel({
  transaction,
  takesFocus,
  onDone,
  onMerged,
}: {
  transaction: Transaction
  /** 前の取引を確定して移ってきたときに、最初の候補か科目へ、入力の位置を移す。 */
  takesFocus: boolean
  onDone: () => void
  /** まとめた後に残る取引を渡す。 */
  onMerged: (id: string) => void
}) {
  const { isOpen } = useYear()
  const root = useRef<HTMLDivElement>(null)
  const { data: accounts = [] } = useAccounts()
  const [draft, setDraft] = useState(() => blank(transaction))
  const [choice, setChoice] = useState('')
  // 下書きのもとにした候補
  const [source, setSource] = useState<Suggestion | null>(null)
  const [notPayment, setNotPayment] = useState(false)
  const [dialog, setDialog] = useState<'rule' | null>(null)
  // 固定資産の科目に計上し、確定した後に台帳の登録へ進む
  const [asAsset, setAsAsset] = useState<{ share: number | null } | null>(null)
  const navigate = useNavigate()
  const path = { transaction_id: transaction.id }
  const post = useCommand(
    (input: PostInput, key) =>
      unwrap(
        api.POST('/api/books/v1/transactions/{transaction_id}/posting', {
          params: { path, header: key },
          body: input.body,
        }),
      ),
    (result) => {
      if (asAsset) void navigate(registerLink(result.entry.id, asAsset.share))
      else onDone()
    },
  )
  const merge = useCommand(
    (other: string, key) =>
      unwrap(
        api.POST('/api/books/v1/transactions/{transaction_id}/merge', {
          params: { path, header: key },
          body: { other_transaction_id: other },
        }),
      ),
    (left) => {
      if (left.status === 'unposted') onMerged(left.id)
      else onDone()
    },
  )
  // まとめると、この取引は無くなることがある
  const { data, error: loadError } = useSuggestions(transaction.id, !merge.isPending)
  const unmerge = useCommand((_: null, key) =>
    unwrap(
      api.POST('/api/books/v1/transactions/{transaction_id}/unmerge', {
        params: { path, header: key },
      }),
    ),
  )

  const existing = data?.existing_entry_candidates ?? []
  const suggestions = data?.suggestions ?? []
  const picked = existing.find((e) => e.id === choice)
  // もう一方の口座の取引に対応済みの仕訳は、取引どうしをまとめる
  const other = picked?.transactions[0]
  const transfer = suggestions.find((s) => s.other_transaction_id === choice && choice !== '')
  const error = post.error ? toApiError(post.error) : null
  const ready = isComplete(draft) && data !== undefined && !picked && !transfer
  // 登録済みの仕訳と重なる可能性があるときは、別の取引だと確認するまで確定できない
  // 支払いの候補を選んだら、計上したときの仕訳を並べて示す
  const chosen = source && choice === keyOf(source) ? source : undefined
  const { data: accrual } = useEntry(chosen?.accrual_entry_id ?? undefined)
  const mustConfirm = existing.length > 0 && choice !== 'separate'
  // 計上済みの未払金の支払いを経費にすると、2 回計上になる
  const payables = data?.payable_entry_ids ?? []
  const isExpense = draft.lines.some(
    (l) => l.side === 'DEBIT' && accounts.find((a) => a.code === l.account)?.category === 'EXPENSE',
  )
  const mustCheckPayable =
    payables.length > 0 && isExpense && !draft.lines.some((l) => l.settles !== '')
  const blocked = mustConfirm || (mustCheckPayable && !notPayment)

  const candidates = assetCandidates(post.error)
  const isRevenue =
    transaction.direction === 'IN' &&
    draft.lines.some(
      (l) =>
        l.side === 'CREDIT' && accounts.find((a) => a.code === l.account)?.category === 'REVENUE',
    )

  const save = (reason?: string) => {
    if (!ready || blocked || !isOpen || post.isPending) return
    post.mutate({
      body: {
        entry: toContent(draft),
        acknowledged_entry_ids: [...existing.map((e) => e.id), ...(notPayment ? payables : [])],
        ...(chosen?.related_transaction_id && {
          related_transaction_id: chosen.related_transaction_id,
        }),
        ...(reason && { asset_review: { reason } }),
      },
    })
  }
  const toAsset = useMutation({
    mutationFn: (before: Draft) =>
      toAssetEntry(
        toContent(before),
        candidates.map((x) => x.account_code),
      ),
    onSuccess: (made, before) => {
      // 計算の間に仕訳を変えたら、もう一度選んでもらう
      if (before !== draft) return
      setDraft(toAssetDraft(draft, made.lines))
      setAsAsset({ share: made.business_share })
      post.reset()
    },
  })
  const onKey = useEffectEvent((e: KeyboardEvent) => {
    const target = e.target instanceof HTMLElement ? e.target : null
    if (e.key !== 'Enter' || e.isComposing) return
    // ダイアログの中で入力の位置が無くなると、body の Enter になる
    if (document.querySelector('dialog[open]')) return
    // 検索や期間など、仕訳の外の入力欄の Enter では確定しない
    if (target !== document.body && !root.current?.contains(target)) return
    // ボタンやリンクの Enter は、そのボタンの動作にする
    if (target?.closest('button, a, select, dialog, textarea')) return
    e.preventDefault()
    save()
  })
  useEffect(() => {
    const listener = (e: KeyboardEvent) => onKey(e)
    document.addEventListener('keydown', listener)
    return () => document.removeEventListener('keydown', listener)
  }, [])

  const isLoaded = data !== undefined
  useEffect(() => {
    // 利用者が、読み込みの間にほかの場所を選んでいたら動かさない
    if (!takesFocus || !isLoaded || document.activeElement !== document.body) return
    root.current
      ?.querySelector<HTMLElement>('input[type=radio], .entry-line select:enabled')
      ?.focus()
  }, [takesFocus, isLoaded])

  const ownerAccount = accounts.find(
    (a) => a.system_role === (transaction.direction === 'IN' ? 'OWNER_CONTRIBUTION' : 'OWNER_DRAW'),
  )
  const hasName = [
    ...transaction.ledger_lines.flatMap((l) => [l.counterparty, l.description]),
    ...transaction.detail_lines.flatMap((l) => [l.counterparty, l.description]),
  ].some(Boolean)

  return (
    <div ref={root}>
      <TransactionTitle transaction={transaction} />
      <h2>候補</h2>
      <ErrorNote error={loadError} />
      {!data && !loadError && <Loading />}
      {data && existing.length === 0 && suggestions.length === 0 && (
        <p className="sub sm">候補はありません。科目を選んでください。</p>
      )}
      {transaction.is_card_refund && (
        <div className="note wa">
          カードの支払いの取消や返金です。売上ではありません。元の支払いを選ぶと、その経費を戻す仕訳になります。
        </div>
      )}
      {existing.length > 0 && (
        <div className="note wa">
          同じ動きを表す仕訳が、すでに登録されている可能性があります。別の取引として登録すると、2
          回計上されます。
        </div>
      )}
      {existing.map((e) => (
        <label key={e.id} className="pick">
          <input
            type="radio"
            name="choice"
            checked={choice === e.id}
            onChange={() => setChoice(e.id)}
          />
          <b>登録済みの仕訳 {e.entry_no}</b>
          <span className="tag wa">{e.transactions.length > 0 ? 'まとめる' : '対応させる'}</span>
          <span className="sub sm">
            {e.entry_date}　{e.description || e.lines[0]?.account_name}　{yen(e.amount)} 円
          </span>
        </label>
      ))}
      {existing.length > 0 && (
        <label className="pick">
          <input
            type="radio"
            name="choice"
            checked={choice === 'separate'}
            onChange={() => setChoice('separate')}
          />
          <b>別の取引として登録する</b>
        </label>
      )}
      {suggestions.some((s) => s.reason === 'SETTLEMENT') && (
        <div className="pick">
          <b>{suggestions.find((s) => s.reason === 'SETTLEMENT')?.title}</b>
          <span className="tag ac">{REASONS.SETTLEMENT}</span>
          <span className="grow" />
          <Link className="btn s pri" to={`/books/settlements?transaction=${transaction.id}`}>
            消し込む
          </Link>
        </div>
      )}
      {suggestions.map((s) => {
        if (s.reason === 'SETTLEMENT') return null
        const value = keyOf(s)
        return (
          <label key={value} className="pick">
            <input
              type="radio"
              name={existing.length > 0 ? 'suggestion' : 'choice'}
              checked={existing.length > 0 ? undefined : choice === value}
              onChange={() => {
                if (s.other_transaction_id) {
                  setChoice(s.other_transaction_id)
                  return
                }
                if (existing.length === 0) setChoice(value)
                setSource(s)
                setDraft(fromSuggestion(transaction, s))
              }}
            />
            <b>{s.title}</b>
            <span className="tag ac">{REASONS[s.reason]}</span>
            <span className="sub sm">{s.reason_detail}</span>
          </label>
        )
      })}

      {picked && (
        <>
          <h2>仕訳 {picked.entry_no}</h2>
          <EntryLines entry={picked} />
          <ErrorNote error={post.error} />
          <ErrorNote error={merge.error} />
          {other && (
            <div className="note in2">
              {other.source_name}の取引から作った、口座間の移動の仕訳です。この取引をまとめると、2
              つの口座の動きが 1 つの仕訳に対応します。
            </div>
          )}
          <div className="row end actions">
            {other && (
              <button
                type="button"
                className="btn pri"
                disabled={!isOpen || merge.isPending}
                onClick={() => merge.mutate(other.id)}
              >
                口座間の移動としてまとめる
              </button>
            )}
            {!other && (
              <button
                type="button"
                className="btn pri"
                disabled={!isOpen || post.isPending}
                onClick={() =>
                  post.mutate({
                    body: { existing_entry_id: picked.id, acknowledged_entry_ids: [] },
                  })
                }
              >
                この仕訳に対応させる
              </button>
            )}
          </div>
        </>
      )}
      {transfer && (
        <>
          <div className="note in2">
            2 つの口座の取引を 1 つにまとめます。まとめた後に、仕訳を 1 回だけ確定します。
          </div>
          <ErrorNote error={merge.error} />
          <div className="row end actions">
            <button
              type="button"
              className="btn pri"
              disabled={!isOpen || merge.isPending}
              onClick={() => merge.mutate(choice)}
            >
              口座間の移動としてまとめる
            </button>
          </div>
        </>
      )}
      {!picked && !transfer && (
        <>
          <h2>仕訳</h2>
          <EntryEditor
            draft={draft}
            onChange={setDraft}
            fixedDate
            prefix="/entry"
            error={error}
            counterparty={counterpartyOf(transaction)}
          />
          {accrual && (
            <>
              <h2>計上したときの仕訳 {accrual.entry_no}</h2>
              <EntryLines entry={accrual} />
            </>
          )}
          {mustCheckPayable && (
            <div className="note wa">
              計上済みの未払金などと、同じ額の支払いです。経費にすると、2 回計上されます。
              <label className="plain" style={{ display: 'flex', marginTop: 6 }}>
                <input
                  type="checkbox"
                  checked={notPayment}
                  onChange={(e) => setNotPayment(e.target.checked)}
                />
                計上済みのものとは別の経費として登録する
              </label>
            </div>
          )}
          {isRevenue && <IncomeNote transactionId={transaction.id} guess={data?.withholding} />}
          {asAsset && (
            <div className="note in2">
              確定すると、固定資産の登録に進みます。車や機械、ソフトウエアなら、科目を選び直してください。
            </div>
          )}
          {candidates[0] ? (
            <div className="note wa" role="alert">
              <b>固定資産かもしれない買い物です。</b>
              <AssetExplanation limit={candidates[0].limit_amount} />
              <div style={{ marginTop: 8 }}>
                <button
                  type="button"
                  className="btn s pri"
                  disabled={toAsset.isPending}
                  onClick={() => toAsset.mutate(draft)}
                >
                  固定資産として登録する
                </button>
              </div>
              <ErrorNote error={toAsset.error} />
              <ReviewReason
                limit={candidates[0].limit_amount}
                pending={post.isPending}
                onSubmit={save}
              />
            </div>
          ) : (
            <ErrorNote error={post.error} inline={INLINE_ERRORS} />
          )}
          <div className="row actions">
            {!transaction.is_merged && ownerAccount && (
              <button
                type="button"
                className="btn s"
                onClick={() => {
                  const base = blank(transaction)
                  setDraft({
                    ...base,
                    lines: base.lines.map((l) =>
                      l.fixed ? l : { ...l, account: ownerAccount.code },
                    ),
                  })
                }}
              >
                {transaction.direction === 'IN' ? '私的な入金' : '私的な支出'}
              </button>
            )}
            {transaction.direction === 'IN' &&
              !transaction.is_merged &&
              !transaction.is_card_refund && (
                <Link className="btn s" to={`/books/settlements?transaction=${transaction.id}`}>
                  売掛金の消込
                </Link>
              )}
            {transaction.is_merged && (
              <button
                type="button"
                className="btn s"
                disabled={unmerge.isPending}
                onClick={() => unmerge.mutate(null)}
              >
                まとめを取り消す
              </button>
            )}
            <button
              type="button"
              className="btn s"
              disabled={!hasName}
              onClick={() => setDialog('rule')}
            >
              ルールにする
            </button>
            <span className="grow" />
            <button
              type="button"
              className="btn pri"
              disabled={!ready || blocked || !isOpen || post.isPending}
              onClick={() => save()}
            >
              確定する<kbd>Enter</kbd>
            </button>
          </div>
          <ErrorNote error={unmerge.error} />
          {!hasName && <p className="sub sm">相手の名前も摘要も無い取引は、ルールにできません。</p>}
        </>
      )}
      {dialog === 'rule' && (
        <Dialog title="仕訳ルールを作る" onClose={() => setDialog(null)}>
          <RuleForm
            initial={{
              name: readable(transaction.counterparty ?? transaction.description) ?? '',
              counterparty_pattern:
                readable(transaction.counterparty ?? transaction.description) ?? '',
              direction: transaction.direction,
              source_id: transaction.ledger_lines[0]?.source_id ?? null,
              account_code: draft.lines.find((l) => !l.fixed)?.account ?? '',
              partner_id: draft.lines.find((l) => !l.fixed)?.partner ?? null,
              tax_category_code: draft.lines.find((l) => !l.fixed)?.tax ?? null,
              description: draft.description,
            }}
            onDone={() => setDialog(null)}
            onCancel={() => setDialog(null)}
          />
        </Dialog>
      )}
    </div>
  )
}

/** 仕訳済みの取引。 */
export function PostedPanel({ transaction }: { transaction: Transaction }) {
  const { isOpen } = useYear()
  const { data: entry, error } = useEntry(transaction.entry?.id)
  const release = useCommand((_: null, key) =>
    unwrap(
      api.POST('/api/books/v1/transactions/{transaction_id}/posting/release', {
        params: { path: { transaction_id: transaction.id }, header: key },
      }),
    ),
  )
  const created =
    release.error && toApiError(release.error).body.code === 'entry_created_from_transaction'
  return (
    <div>
      <TransactionTitle transaction={transaction} />
      <h2>仕訳 {transaction.entry?.entry_no}</h2>
      <ErrorNote error={error} />
      {!entry && !error && <Loading />}
      {entry && (
        <>
          <EntryLines entry={entry} />
          <p className="sub">{entry.description}</p>
        </>
      )}
      <ErrorNote error={release.error} />
      <div className="row end actions">
        {!created && (
          <button
            type="button"
            className="btn"
            disabled={!isOpen || release.isPending}
            onClick={() => release.mutate(null)}
          >
            対応を外す
          </button>
        )}
        {transaction.entry && (
          <Link className="btn pri" to={`/books/journal-entries?id=${transaction.entry.id}`}>
            仕訳帳で開く
          </Link>
        )}
      </div>
      <p className="sub sm">科目を直すときは、仕訳帳で訂正します。</p>
    </div>
  )
}
