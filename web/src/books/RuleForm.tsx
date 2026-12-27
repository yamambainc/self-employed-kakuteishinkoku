import { useState } from 'react'

import { api, toApiError, unwrap, type Schemas } from '../api/client'
import { useCommand, useSources } from '../api/hooks'
import { AccountSelect, PartnerSelect, TaxCategorySelect } from '../components/selects'
import { ErrorNote, Field } from '../components/ui'
import { KINDS, parseYen } from '../format'

type Rule = Schemas['PostingRuleInput']
const POINTERS = ['/counterparty_pattern', '/account_code']

/** 仕訳ルールの作成と変更。id があれば変更する。 */
export function RuleForm({
  id,
  initial,
  onDone,
  onCancel,
}: {
  id?: string
  initial: Partial<Rule>
  onDone: () => void
  onCancel: () => void
}) {
  const [rule, setRule] = useState<Rule>({
    name: '',
    account_code: '',
    auto_post: false,
    is_active: true,
    priority: 100,
    ...initial,
  })
  const [min, setMin] = useState(initial.min_amount?.toString() ?? '')
  const [max, setMax] = useState(initial.max_amount?.toString() ?? '')
  const { data: sources = [] } = useSources()
  const save = useCommand((body: Rule, key) =>
    id === undefined
      ? unwrap(api.POST('/api/books/v1/posting-rules', { params: { header: key }, body }))
      : unwrap(
          api.PATCH('/api/books/v1/posting-rules/{rule_id}', {
            params: { path: { rule_id: id } },
            body,
          }),
        ),
  )
  const error = save.error ? toApiError(save.error) : null
  const set = (values: Partial<Rule>) => setRule({ ...rule, ...values })
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault()
        save.mutate(
          {
            ...rule,
            counterparty_pattern: rule.counterparty_pattern?.trim() || null,
            partner_id: rule.partner_id || null,
            tax_category_code: rule.tax_category_code || null,
            description: rule.description || null,
            min_amount: parseYen(min),
            max_amount: parseYen(max),
          },
          { onSuccess: onDone },
        )
      }}
    >
      <Field label="ルールの名前">
        <input
          className="in"
          required
          maxLength={100}
          value={rule.name}
          onChange={(e) => set({ name: e.target.value })}
        />
      </Field>
      <h2 style={{ fontSize: 15, marginTop: 16 }}>条件</h2>
      <Field label="相手の名前か摘要に含まれる文字" error={error?.at('/counterparty_pattern')}>
        <input
          className="in"
          maxLength={100}
          value={rule.counterparty_pattern ?? ''}
          onChange={(e) => set({ counterparty_pattern: e.target.value })}
        />
      </Field>
      <div className="row" style={{ marginTop: 8 }}>
        <Field label="取込元">
          <select
            className="in"
            value={rule.source_id ?? ''}
            onChange={(e) => set({ source_id: e.target.value || null })}
          >
            <option value="">すべて</option>
            {sources
              .filter((s) => s.nature === 'LEDGER')
              .map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
          </select>
        </Field>
        <Field label="入出金">
          <select
            className="in"
            value={rule.direction ?? ''}
            onChange={(e) => set({ direction: (e.target.value || null) as 'IN' | 'OUT' | null })}
          >
            <option value="">両方</option>
            <option value="OUT">出金</option>
            <option value="IN">入金</option>
          </select>
        </Field>
        <Field label="区分">
          <select
            className="in"
            value={rule.kind_code ?? ''}
            onChange={(e) =>
              set({ kind_code: (e.target.value || null) as NonNullable<Rule['kind_code']> | null })
            }
          >
            <option value="">すべて</option>
            {Object.entries(KINDS).map(([code, name]) => (
              <option key={code} value={code}>
                {name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="金額の下限">
          <input
            className="in num"
            style={{ width: 90 }}
            value={min}
            onChange={(e) => setMin(e.target.value)}
          />
        </Field>
        <Field label="金額の上限">
          <input
            className="in num"
            style={{ width: 90 }}
            value={max}
            onChange={(e) => setMax(e.target.value)}
          />
        </Field>
      </div>
      <h2 style={{ fontSize: 15, marginTop: 16 }}>仕訳</h2>
      <div className="row">
        <Field label="科目" error={error?.at('/account_code')}>
          <AccountSelect
            label="科目"
            value={rule.account_code}
            onChange={(account_code) => set({ account_code })}
          />
        </Field>
        <Field label="取引先">
          <PartnerSelect
            label="取引先"
            value={rule.partner_id ?? ''}
            onChange={(partner_id) => set({ partner_id })}
          />
        </Field>
        <Field label="税区分">
          <TaxCategorySelect
            label="税区分"
            empty="科目の既定"
            value={rule.tax_category_code ?? ''}
            onChange={(tax_category_code) => set({ tax_category_code })}
          />
        </Field>
      </div>
      <Field label="摘要（空なら相手の名前）">
        <input
          className="in"
          maxLength={200}
          value={rule.description ?? ''}
          onChange={(e) => set({ description: e.target.value })}
        />
      </Field>
      <p>
        <label className="plain">
          <input
            type="checkbox"
            checked={rule.auto_post}
            onChange={(e) => set({ auto_post: e.target.checked })}
          />
          取り込んだときに、自動で確定する
        </label>
      </p>
      {rule.auto_post && (
        <div className="note wa">
          条件に合う取引を、確認なしで仕訳にします。ほかの自動のルールにも合う取引や、登録済みの仕訳と重なる可能性がある取引は、確定しません。
        </div>
      )}
      <ErrorNote error={save.error} hide={POINTERS} />
      <div className="row end" style={{ marginTop: 14 }}>
        <button type="button" className="btn" onClick={onCancel}>
          やめる
        </button>
        <button type="submit" className="btn pri" disabled={!rule.account_code || save.isPending}>
          {id === undefined ? 'ルールを作る' : '保存する'}
        </button>
      </div>
    </form>
  )
}
