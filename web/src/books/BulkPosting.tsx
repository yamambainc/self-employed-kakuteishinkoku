import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router'

import { api, toApiError, unwrap, type Schemas } from '../api/client'
import {
  useAccounts,
  useCommand,
  usePartners,
  useTaxCategories,
  useTransactionGroup,
  useTransactionGroups,
} from '../api/hooks'
import { assetCandidates, AssetExplanation, ReviewReason } from '../components/AssetReview'
import { CreditSelect, usesCredit } from '../components/CreditSelect'
import { defaultAccount, fitsSide } from '../components/entry'
import { IncomeNote } from '../components/IncomeNote'
import { AddPartner } from '../components/PartnerDialog'
import { AccountSelect, PartnerSelect, TaxCategorySelect } from '../components/selects'
import { ErrorNote, Field, Loading } from '../components/ui'
import { parseRatio, readable, signed, yen } from '../format'
import { useYear } from '../year'

type Group = Schemas['TransactionGroup']
type Detail = Schemas['GroupDetail']
type Body = Schemas['BulkPostingInput']
type Range = { from?: string; to?: string }

const keyOf = (g: Group) => `${g.direction} ${g.by} ${g.name}`
const POINTERS = [
  '/account_code',
  '/partner_id',
  '/tax_category_code',
  '/invoice_status',
  '/business_num',
  '/rule/auto_post',
]

/** 同じ相手の未仕訳の取引を、まとめて仕訳する。 */
export function BulkPosting({ range, q }: { range: Range; q: string }) {
  const { data, error } = useTransactionGroups(range)
  const [selected, setSelected] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)
  if (!data) return error ? <ErrorNote error={error} /> : <Loading />
  const wanted = q.normalize('NFKC').toUpperCase()
  const items = data.items.filter((g) => (readable(g.title) ?? '').toUpperCase().includes(wanted))
  const index = items.findIndex((g) => keyOf(g) === selected)
  const position = Math.max(index, 0)
  const current = items[position]
  const following = items[position + 1] ?? items[position - 1]
  return (
    <>
      {done && (
        <div className="note in2" role="status">
          {done} <Link to="/books/transactions?tab=posted">仕訳済みの取引を見る</Link>
        </div>
      )}
      {data.unnamed_count > 0 && (
        <p className="sub sm">
          相手の名前も摘要も無い {yen(data.unnamed_count)} 件は、まとめられません。
          <Link to="/books/transactions">1 件ずつ仕訳する</Link>
        </p>
      )}
      {!current ? (
        <p className="sub">まとめて仕訳できる取引はありません。</p>
      ) : (
        <div className="split">
          <div className="l scroll">
            <table aria-label="相手ごとの未仕訳の取引">
              <thead>
                <tr>
                  <th>相手 / 摘要</th>
                  <th className="n">件数</th>
                  <th className="n">合計</th>
                </tr>
              </thead>
              <tbody>
                {items.map((g) => (
                  <tr
                    key={keyOf(g)}
                    className={`pick-row ${g === current ? 'on' : ''}`}
                    aria-current={g === current}
                    onClick={() => setSelected(keyOf(g))}
                  >
                    <td>
                      <button
                        type="button"
                        className="row-button"
                        onClick={() => setSelected(keyOf(g))}
                      >
                        {readable(g.title)}
                      </button>
                      <div className="sub sm">
                        {g.first_date}
                        {g.last_date !== g.first_date && ` 〜 ${g.last_date}`}
                      </div>
                    </td>
                    <td className="n">{yen(g.count)}</td>
                    <td className="n">{yen(signed(g.direction, g.total_amount))}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="r">
            <GroupPanel
              key={keyOf(current)}
              group={current}
              range={range}
              onDone={(count, isEmpty, rule) => {
                setDone(
                  `${readable(current.title) ?? ''}の ${count} 件を仕訳しました。` +
                    (rule ? `仕訳ルール「${readable(rule.name) ?? ''}」を使います。` : ''),
                )
                setSelected(isEmpty && following ? keyOf(following) : keyOf(current))
              }}
            />
          </div>
        </div>
      )}
    </>
  )
}

type OnDone = (count: number, isEmpty: boolean, rule: Schemas['PostingRule'] | null) => void

function GroupPanel({ group, range, onDone }: { group: Group; range: Range; onDone: OnDone }) {
  const { data, error } = useTransactionGroup({
    ...range,
    by: group.by,
    name: group.name,
    direction: group.direction,
  })
  return (
    <>
      <span className="big">
        {readable(group.title)}　{group.direction === 'IN' ? '入金' : '出金'} {yen(group.count)}{' '}
        件　{yen(group.total_amount)} 円
      </span>
      <ErrorNote error={error} />
      {!data && !error && <Loading />}
      {data && data.items.length > 0 && <GroupForm group={group} detail={data} onDone={onDone} />}
    </>
  )
}

function GroupForm({ group, detail, onDone }: { group: Group; detail: Detail; onDone: OnDone }) {
  const { year, isOpen } = useYear()
  const client = useQueryClient()
  const { data: accounts = [] } = useAccounts()
  const { data: categories = [] } = useTaxCategories()
  const { data: partners = [] } = usePartners()
  // 取引先を登録すると変わるので、初めの値の理由は、開いたときのものを示す
  const [reason] = useState(detail.template?.reason_detail)
  const [removed, setRemoved] = useState<string[]>([])
  const [account, setAccount] = useState(detail.template?.account_code ?? '')
  const [partner, setPartner] = useState(detail.template?.partner_id ?? detail.partner_id ?? '')
  const [tax, setTax] = useState(detail.template?.tax_category_code ?? '')
  const [invoice, setInvoice] = useState('')
  const [ratio, setRatio] = useState('')
  const [description, setDescription] = useState(detail.template?.description ?? '')
  const [rule, setRule] = useState<'none' | 'suggest' | 'auto'>('none')
  const [review, setReview] = useState('')

  const postable = detail.items.filter((t) => !t.obstacle)
  const blocked = detail.items.length - postable.length
  const chosen = postable.filter((t) => !removed.includes(t.id))
  const total = chosen.reduce((sum, t) => sum + t.amount, 0)

  const found = accounts.find((a) => a.code === account)
  const owner = accounts.find(
    (a) => a.system_role === (group.direction === 'IN' ? 'OWNER_CONTRIBUTION' : 'OWNER_DRAW'),
  )
  const isExpense = found?.category === 'EXPENSE'
  const category = categories.find((c) => c.code === (tax || found?.default_tax_category))
  const isPurchase = category?.treatment === 'TAXABLE' && category.side.startsWith('PURCHASE')
  const share = isExpense && ratio.trim() !== '' ? parseRatio(ratio) : null
  const isBadRatio =
    isExpense && ratio.trim() !== '' && (share === null || share.business_num === 0)
  const hasOwnTerms = share !== null || (isPurchase && invoice !== '')

  const body: Body = {
    transaction_ids: chosen.map((t) => t.id),
    account_code: account,
    partner_id: partner || null,
    tax_category_code: tax || null,
    invoice_status: isPurchase && invoice ? (invoice as NonNullable<Body['invoice_status']>) : null,
    description: description.trim() || null,
    ...share,
    rule: rule === 'none' ? null : { auto_post: rule === 'auto' },
    asset_review: review ? { reason: review } : null,
  }
  const content = JSON.stringify(body)
  // 選び直した取引や、変わった理由を読み直す
  const reload = () => {
    void client.invalidateQueries({ queryKey: ['transaction-group'] })
  }
  const preview = useMutation({
    mutationFn: async (sent: Body) => ({
      content: JSON.stringify(sent),
      result: await unwrap(
        api.POST('/api/books/v1/transactions/bulk-posting', {
          params: { header: { 'idempotency-key': crypto.randomUUID() }, query: { dry_run: true } },
          body: sent,
        }),
      ),
    }),
    onError: reload,
  })
  const post = useCommand(
    (sent: Body, key) =>
      unwrap(
        api.POST('/api/books/v1/transactions/bulk-posting', {
          params: { header: key },
          body: sent,
        }),
      ),
    (result) => {
      setRemoved([])
      setRule('none')
      onDone(result.items.length, detail.total === result.items.length, result.rule)
    },
  )
  // 入力を変えたら、確かめ直してもらう
  const checked = preview.data?.content === content ? preview.data.result : null
  const failed = post.error ?? preview.error
  const error = failed ? toApiError(failed) : null
  const candidates = assetCandidates(failed)
  const large = new Set(
    (candidates.length > 0
      ? (toApiError(failed).body.transactions as { transaction_id: string }[])
      : []
    ).map((x) => x.transaction_id),
  )
  const withheld = chosen.find((t) => t.withholding)
  const receipt = withheld ?? chosen[0]
  const clear = () => {
    preview.reset()
    post.reset()
    setReview('')
  }
  const chooseAccount = (value: string) => {
    setAccount(value)
    setTax('')
    setInvoice('')
    setRatio('')
  }
  const side = group.direction === 'IN' ? 'CREDIT' : 'DEBIT'
  const choosePartner = (id: string, chosenPartner: Schemas['Partner'] | undefined) => {
    setPartner(id)
    const usual = account ? '' : defaultAccount(chosenPartner, accounts, side)
    if (usual) chooseAccount(usual)
  }
  const ready = isOpen && account !== '' && chosen.length > 0 && !isBadRatio && !preview.isPending

  return (
    <div onChange={clear}>
      <h2>取引</h2>
      {blocked > 0 && (
        <div className="note wa">
          {blocked} 件は、まとめて仕訳できません。理由を確かめて、1 件ずつ仕訳してください。
        </div>
      )}
      {detail.total > detail.items.length && (
        <div className="note in2">
          古い順に {detail.items.length} 件を示しています。残りの{' '}
          {detail.total - detail.items.length} 件は、確定した後に示します。
        </div>
      )}
      <div style={{ maxHeight: 300, overflowY: 'auto' }}>
        <table aria-label="まとめる取引">
          <thead>
            <tr>
              <th>
                <input
                  type="checkbox"
                  aria-label="すべて選ぶ"
                  checked={postable.length > 0 && chosen.length === postable.length}
                  disabled={postable.length === 0}
                  onChange={(e) => setRemoved(e.target.checked ? [] : postable.map((t) => t.id))}
                />
              </th>
              <th>日付</th>
              <th className="n">金額</th>
              <th>口座 / 摘要</th>
            </tr>
          </thead>
          <tbody>
            {detail.items.map((t) => (
              <tr key={t.id}>
                <td>
                  {!t.obstacle && (
                    <input
                      type="checkbox"
                      aria-label={`${t.line_date} の ${yen(t.amount)} 円`}
                      checked={!removed.includes(t.id)}
                      onChange={(e) =>
                        setRemoved(
                          e.target.checked
                            ? removed.filter((id) => id !== t.id)
                            : [...removed, t.id],
                        )
                      }
                    />
                  )}
                </td>
                <td className="nowrap">{t.line_date}</td>
                <td className="n">{yen(t.amount)}</td>
                <td className="sm">
                  {t.obstacle ? (
                    <>
                      <span className="tag wa">対象外</span> {t.obstacle.message}　
                      <Link to={`/books/transactions?id=${t.id}`}>1 件ずつ仕訳する</Link>
                    </>
                  ) : (
                    <span className="sub">
                      {t.source_name}
                      {t.description && `　${readable(t.description) ?? ''}`}
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="sub">
        選んだ {yen(chosen.length)} 件　{yen(total)} 円
      </p>

      <h2>仕訳</h2>
      {reason && <p className="sub sm">{reason}</p>}
      <div className="row" style={{ alignItems: 'flex-start' }}>
        <Field label="科目" error={error?.at('/account_code')}>
          <AccountSelect label="科目" value={account} onChange={chooseAccount} />
        </Field>
        <Field label="税区分" error={error?.at('/tax_category_code')}>
          <TaxCategorySelect
            label="税区分"
            empty={found?.default_tax_category || !isExpense ? '科目の既定' : '選んでください'}
            category={found?.category}
            value={tax}
            onChange={(value) => {
              setTax(value)
              setInvoice('')
            }}
          />
        </Field>
        {isExpense && !found.default_tax_category && !tax && found.tax_note && (
          <span className="sub sm">{found.tax_note}</span>
        )}
        <div className="row" style={{ alignItems: 'flex-start', flexWrap: 'nowrap' }}>
          <Field label="取引先" error={error?.at('/partner_id')}>
            <PartnerSelect
              label="取引先"
              value={partner}
              onChange={(id) =>
                choosePartner(
                  id,
                  partners.find((p) => p.id === id),
                )
              }
            />
          </Field>
          <span style={{ marginTop: 26, whiteSpace: 'nowrap' }}>
            <AddPartner
              name={group.by === 'NAME' ? (readable(group.title) ?? '') : ''}
              account={found && fitsSide(found, side) ? found.code : ''}
              onSaved={(saved) => {
                clear()
                choosePartner(saved.id, saved)
              }}
            />
          </span>
        </div>
        {isPurchase && (
          <Field label="控除の根拠" error={error?.at('/invoice_status')}>
            <CreditSelect
              label="控除の根拠"
              empty="自動"
              value={invoice}
              isUsed={usesCredit(year.settings)}
              onChange={setInvoice}
            />
          </Field>
        )}
        {isExpense && (
          <Field
            label="事業で使う割合"
            error={isBadRatio ? '80% や 5/12 のように入れてください' : error?.at('/business_num')}
          >
            <input
              className="in num"
              style={{ width: 150 }}
              placeholder="登録した割合"
              value={ratio}
              onChange={(e) => setRatio(e.target.value)}
            />
          </Field>
        )}
        <Field label="摘要（空なら相手の名前）">
          <input
            className="in"
            maxLength={200}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
        </Field>
      </div>
      {owner && (
        <p>
          <button
            type="button"
            className="btn s"
            onClick={() => {
              clear()
              chooseAccount(owner.code)
              setPartner('')
            }}
          >
            {group.direction === 'IN' ? '私的な入金' : '私的な支出'}
          </button>
        </p>
      )}

      <h2>この相手の、今後の取込</h2>
      <div role="radiogroup" aria-label="この相手の、今後の取込">
        {(
          [
            ['none', '何もしない'],
            ['suggest', '仕訳ルールを作り、候補に出す'],
            ['auto', '仕訳ルールを作り、自動で確定する'],
          ] as const
        ).map(([value, label]) => (
          <label key={value} className="pick">
            <input
              type="radio"
              name="rule"
              checked={rule === value}
              disabled={value === 'auto' && hasOwnTerms}
              onChange={() => setRule(value)}
            />
            {label}
          </label>
        ))}
      </div>
      {hasOwnTerms && (
        <p className="sub sm">
          控除の根拠と割合は、ルールに入りません。どちらかを選んだときは、自動で確定できません。
        </p>
      )}
      {rule === 'auto' && (
        <div className="note wa">
          相手の名前か摘要に「{group.name}」を含む{group.direction === 'IN' ? '入金' : '出金'}
          を、取り込んだときに確認なしで仕訳にします。
        </div>
      )}
      {error?.at('/rule/auto_post') && <p className="err">{error.at('/rule/auto_post')}</p>}
      {group.direction === 'IN' && found?.category === 'REVENUE' && receipt && (
        <IncomeNote transactionId={receipt.id} guess={receipt.withholding} />
      )}
      {candidates[0] ? (
        <div className="note wa" role="alert">
          <b>{candidates.length} 件は、固定資産かもしれない買い物です。</b>
          <AssetExplanation limit={candidates[0].limit_amount} />
          <ul>
            {chosen
              .filter((t) => large.has(t.id))
              .map((t) => (
                <li key={t.id}>
                  {t.line_date}　{yen(t.amount)} 円　
                  <Link to={`/books/transactions?id=${t.id}`}>1 件ずつ仕訳する</Link>
                </li>
              ))}
          </ul>
          <button
            type="button"
            className="btn s pri"
            style={{ marginTop: 8 }}
            onClick={() => {
              clear()
              setRemoved([...removed, ...large])
            }}
          >
            まとめから外す
          </button>
          <ReviewReason
            limit={candidates[0].limit_amount}
            pending={preview.isPending}
            onSubmit={(reason) => {
              setReview(reason)
              preview.mutate({ ...body, asset_review: { reason } })
            }}
          />
        </div>
      ) : (
        <ErrorNote error={failed} hide={POINTERS} />
      )}

      {checked && <Preview result={checked} />}
      <div className="row end actions">
        {!checked ? (
          <button
            type="button"
            className="btn pri"
            disabled={!ready || (rule === 'auto' && hasOwnTerms)}
            onClick={() => {
              clear()
              preview.mutate(body)
            }}
          >
            {preview.isPending ? '確かめています' : '作られる仕訳を確かめる'}
          </button>
        ) : (
          <button
            type="button"
            className="btn pri"
            disabled={!ready || post.isPending}
            onClick={() => post.mutate(body, { onError: reload })}
          >
            {post.isPending ? '確定しています' : `${checked.items.length} 件を確定する`}
          </button>
        )}
      </div>
    </div>
  )
}

/** 科目ごとの合計と、1 件ごとの仕訳。 */
function Preview({ result }: { result: Schemas['BulkPostingResult'] }) {
  const totals = new Map<string, { side: string; name: string; amount: number }>()
  for (const line of result.items.flatMap((x) => x.lines)) {
    const key = `${line.side} ${line.account_name}`
    const before = totals.get(key)
    totals.set(key, {
      side: line.side,
      name: line.account_name,
      amount: (before?.amount ?? 0) + line.amount,
    })
  }
  const rows = [...totals.values()].sort((a, b) =>
    a.side === b.side ? 0 : a.side < b.side ? 1 : -1,
  )
  return (
    <>
      <h2>作られる仕訳　{yen(result.items.length)} 件</h2>
      <table aria-label="作られる仕訳の合計" style={{ maxWidth: 460 }}>
        <thead>
          <tr>
            <th>科目</th>
            <th className="n">借方</th>
            <th className="n">貸方</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((x) => (
            <tr key={`${x.side} ${x.name}`}>
              <td>{x.name}</td>
              <td className="n">{x.side === 'DEBIT' && yen(x.amount)}</td>
              <td className="n">{x.side === 'CREDIT' && yen(x.amount)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <details>
        <summary>1 件ごとの仕訳</summary>
        <div style={{ maxHeight: 300, overflowY: 'auto' }}>
          <table aria-label="作られる仕訳">
            <tbody>
              {result.items.map((x) => (
                <tr key={x.transaction_id}>
                  <td className="nowrap">{x.entry_date}</td>
                  <td>{readable(x.description)}</td>
                  <td className="sm">
                    {x.lines.map((l, i) => (
                      <div key={i}>
                        {l.side === 'DEBIT' ? '借方' : '貸方'}　{l.account_name}　{yen(l.amount)}
                        {l.tax_category_name && (
                          <span className="sub">　{l.tax_category_name}</span>
                        )}
                      </div>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </>
  )
}
