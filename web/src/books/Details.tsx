import { Fragment, useState } from 'react'

import { api, unwrap, type Schemas } from '../api/client'
import { useCommand, useDetails } from '../api/hooks'
import { AccountSelect, PartnerSelect } from '../components/selects'
import { ConfirmButton } from '../components/Confirm'
import { PartnerCreator } from '../components/PartnerCreator'
import { Dialog, ErrorNote, Field, Loading } from '../components/ui'
import { parseYen, yen } from '../format'
import { useYear } from '../year'

type Saved = Schemas['Detail']
type Detail = Saved['detail']
type Kind = Detail['kind']
type Values = Record<string, string>

interface FieldSpec {
  name: string
  label: string
  type: 'text' | 'yen' | 'number' | 'partner' | 'account'
  optional?: boolean
}

const PARTNER: FieldSpec = { name: 'partner_id', label: '支払先', type: 'partner' }
const EXPENSE: FieldSpec = { name: 'expense_amount', label: '必要経費に入れる額', type: 'yen' }

const KINDS: Record<Kind, { title: string; note: string; add: string; fields: FieldSpec[] }> = {
  WAGE: {
    title: '給料賃金',
    note: '従業員ごとに入力します。専従者への給与は入れません。',
    add: '従業員を追加',
    fields: [
      { name: 'name', label: '氏名', type: 'text' },
      { name: 'age', label: '年齢', type: 'number', optional: true },
      { name: 'months', label: '従事した月数', type: 'number' },
      { name: 'salary_amount', label: '給料', type: 'yen' },
      { name: 'bonus_amount', label: '賞与', type: 'yen', optional: true },
      { name: 'withheld_amount', label: '源泉徴収税額', type: 'yen', optional: true },
    ],
  },
  RENT: {
    title: '地代家賃',
    note: '支払先ごとに入力します。家事の分は、必要経費に入れる額から除きます。',
    add: '支払先を追加',
    fields: [
      PARTNER,
      { name: 'property', label: '借りている物件', type: 'text' },
      { name: 'rent_amount', label: '賃借料', type: 'yen' },
      { name: 'key_money_amount', label: '権利金と更新料', type: 'yen', optional: true },
      EXPENSE,
    ],
  },
  INTEREST: {
    title: '利子割引料',
    note: '金融機関への支払いは、入れません。',
    add: '支払先を追加',
    fields: [
      PARTNER,
      { name: 'closing_debt_amount', label: '期末の借入金の残高', type: 'yen' },
      { name: 'interest_amount', label: '利子割引料', type: 'yen' },
      EXPENSE,
    ],
  },
  PROFESSIONAL_FEE: {
    title: '税理士や弁護士などの報酬',
    note: '支払先ごとに入力します。',
    add: '支払先を追加',
    fields: [
      PARTNER,
      { name: 'account_code', label: '計上した科目', type: 'account' },
      { name: 'fee_amount', label: '報酬の額', type: 'yen' },
      EXPENSE,
      { name: 'withheld_amount', label: '源泉徴収税額', type: 'yen', optional: true },
    ],
  },
  BAD_DEBT_ALLOWANCE: {
    title: '貸倒引当金',
    note: '一括評価の限度額は、対象の残高から計算します。',
    add: '入力する',
    fields: [
      { name: 'individual_amount', label: '個別評価で繰り入れた額', type: 'yen', optional: true },
      {
        name: 'collective_base_amount',
        label: '一括評価の対象の残高',
        type: 'yen',
        optional: true,
      },
      { name: 'collective_amount', label: '一括評価で繰り入れた額', type: 'yen', optional: true },
    ],
  },
}

/** 決算書の内訳のうち、仕訳だけからは作れないもの。 */
export function DetailsTab() {
  const { year, isOpen } = useYear()
  const { data, error } = useDetails(year.year)
  const [editing, setEditing] = useState<{ kind: Kind; id?: string; values: Values } | null>(null)
  const remove = useCommand((id: string) =>
    unwrap(
      api.DELETE('/api/books/v1/fiscal-years/{year}/statement-details/{detail_id}', {
        params: { path: { year: year.year, detail_id: id } },
      }),
    ),
  )
  if (error) return <ErrorNote error={error} />
  if (!data) return <Loading />
  return (
    <>
      <p className="sub">
        決算書に書く内訳です。科目に残高があるものだけ、合計が合うまで入力します。
      </p>
      <ErrorNote error={remove.error} />
      {(Object.keys(KINDS) as Kind[]).map((kind) => {
        const spec = KINDS[kind]
        const items = data.items.filter((x) => x.detail.kind === kind)
        const checks = data.checks.filter((x) => x.kind === kind)
        const suggestions = data.suggestions.filter((x) => x.kind === kind)
        const isEmpty = items.length === 0 && checks.length === 0 && suggestions.length === 0
        const canAdd = isOpen && (kind !== 'BAD_DEBT_ALLOWANCE' || items.length === 0)
        return (
          <section key={kind} aria-label={spec.title} style={{ marginBottom: 22 }}>
            <div className="row" style={{ marginTop: 18 }}>
              <h2 style={{ margin: 0 }}>{spec.title}</h2>
              {isEmpty && <span className="sub sm">対象はありません</span>}
              <span className="grow" />
              {canAdd && (
                <button
                  type="button"
                  className="btn s"
                  onClick={() => setEditing({ kind, values: {} })}
                >
                  {spec.add}
                </button>
              )}
            </div>
            {!isEmpty && <p className="sub sm">{spec.note}</p>}
            {items.length > 0 && (
              <table>
                <thead>
                  <tr>
                    {spec.fields.map((f) => (
                      <th key={f.name} className={f.type === 'yen' ? 'n' : ''}>
                        {f.label}
                      </th>
                    ))}
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {items.map((x) => (
                    <tr key={x.id}>
                      {spec.fields.map((f) => (
                        <td key={f.name} className={f.type === 'yen' ? 'n' : ''}>
                          {shown(x, f)}
                        </td>
                      ))}
                      <td className="n">
                        <button
                          type="button"
                          className="btn s"
                          disabled={!isOpen}
                          onClick={() =>
                            setEditing({ kind, id: x.id, values: toValues(x.detail, spec.fields) })
                          }
                        >
                          変更
                        </button>{' '}
                        <ConfirmButton
                          label="削除"
                          disabled={!isOpen || remove.isPending}
                          onConfirm={() => remove.mutate(x.id)}
                        >
                          <b>{spec.title}</b>
                          <p>
                            {spec.fields
                              .map((f) => [f.label, shown(x, f)])
                              .filter(([, value]) => value)
                              .map((pair) => pair.join(' '))
                              .join('、')}
                          </p>
                        </ConfirmButton>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {kind === 'BAD_DEBT_ALLOWANCE' && items.length > 0 && (
              <p className="sub sm">一括評価の限度額 {yen(data.allowance_limit_amount)} 円</p>
            )}
            {suggestions.map((s) => (
              <div key={`${s.partner_id ?? ''}${s.account_code}`} className="pick">
                <b>{s.partner_name ?? '取引先の無い仕訳'}</b>
                <span className="sub sm">
                  {s.account_name}の仕訳の合計 {yen(s.gross_amount)} 円
                  {s.gross_amount !== s.amount && `、必要経費は ${yen(s.amount)} 円`}
                  {!s.partner_id && '。支払先を選んで入力します'}
                </span>
                <span className="grow" />
                <button
                  type="button"
                  className="btn s pri"
                  disabled={!isOpen}
                  onClick={() =>
                    setEditing({
                      kind,
                      values: {
                        partner_id: s.partner_id ?? '',
                        [kind === 'RENT' ? 'rent_amount' : 'interest_amount']: yen(s.gross_amount),
                        expense_amount: yen(s.amount),
                      },
                    })
                  }
                >
                  この内容で入力する
                </button>
              </div>
            ))}
            {checks.map((c) => (
              <p key={c.name} className={c.is_valid ? 'sub sm' : 'err'}>
                {`${c.name}　科目の残高 ${yen(c.account_amount)}　内訳の合計 ${yen(c.detail_amount)}　${c.message ?? '合っています'}`}
              </p>
            ))}
          </section>
        )
      })}
      {editing && (
        <DetailDialog
          key={editing.id ?? 'new'}
          kind={editing.kind}
          id={editing.id}
          initial={editing.values}
          onClose={() => setEditing(null)}
        />
      )}
    </>
  )
}

function shown(saved: Saved, field: FieldSpec): string {
  if (field.type === 'partner') return saved.partner_name ?? ''
  const value = (saved.detail as unknown as Record<string, string | number | null>)[field.name]
  if (value === null || value === undefined) return ''
  return field.type === 'yen' ? yen(Number(value)) : String(value)
}

function toValues(detail: Detail, fields: FieldSpec[]): Values {
  const source = detail as unknown as Record<string, string | number | null>
  return Object.fromEntries(
    fields.map((f) => {
      const value = source[f.name]
      if (value === null || value === undefined) return [f.name, '']
      return [f.name, f.type === 'yen' ? yen(Number(value)) : String(value)]
    }),
  )
}

function DetailDialog({
  kind,
  id,
  initial,
  onClose,
}: {
  kind: Kind
  id: string | undefined
  initial: Values
  onClose: () => void
}) {
  const { year } = useYear()
  const spec = KINDS[kind]
  const [values, setValues] = useState(initial)
  const [adding, setAdding] = useState(false)
  const text = (name: string) => values[name] ?? ''
  const isReady = spec.fields.every((f) => {
    if (text(f.name) === '') return f.optional === true
    return f.type === 'yen' ? parseYen(text(f.name)) !== null : true
  })
  const save = useCommand((body: Detail, key) =>
    unwrap(
      id
        ? api.PUT('/api/books/v1/fiscal-years/{year}/statement-details/{detail_id}', {
            params: { path: { year: year.year, detail_id: id } },
            body,
          })
        : api.POST('/api/books/v1/fiscal-years/{year}/statement-details', {
            params: { path: { year: year.year }, header: key },
            body,
          }),
    ),
  )
  const submit = () => {
    const entries = spec.fields.map((f): [string, string | number | null] => {
      const value = text(f.name).trim()
      if (f.type === 'yen') return [f.name, parseYen(value) ?? 0]
      if (f.type === 'number') return [f.name, value === '' ? null : Number(value)]
      return [f.name, value]
    })
    const body = { kind, ...Object.fromEntries(entries) } as unknown as Detail
    save.mutate(body, { onSuccess: onClose })
  }
  return (
    <Dialog title={`${spec.title}の内訳`} onClose={onClose}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
      >
        {spec.fields.map((f) => (
          <Fragment key={f.name}>
            <Field label={f.optional ? `${f.label}（無ければ空）` : f.label}>
              {f.type === 'partner' ? (
                <PartnerSelect
                  label={f.label}
                  empty="選んでください"
                  value={text(f.name)}
                  onChange={(value) => setValues({ ...values, [f.name]: value })}
                />
              ) : f.type === 'account' ? (
                <AccountSelect
                  label={f.label}
                  categories={['EXPENSE']}
                  value={text(f.name)}
                  onChange={(value) => setValues({ ...values, [f.name]: value })}
                />
              ) : (
                <input
                  className={f.type === 'text' ? 'in' : 'in num'}
                  inputMode={f.type === 'text' ? undefined : 'numeric'}
                  required={!f.optional}
                  value={text(f.name)}
                  onChange={(e) => setValues({ ...values, [f.name]: e.target.value })}
                />
              )}
            </Field>
            {f.type === 'partner' && (
              <>
                <button type="button" className="link sm" onClick={() => setAdding(!adding)}>
                  支払先を追加
                </button>
                {adding && (
                  <PartnerCreator
                    onDone={(made) => {
                      setValues({ ...values, [f.name]: made.id })
                      setAdding(false)
                    }}
                  />
                )}
              </>
            )}
          </Fragment>
        ))}
        <ErrorNote error={save.error} />
        <div className="row end" style={{ marginTop: 14 }}>
          <button type="button" className="btn" onClick={onClose}>
            やめる
          </button>
          <button type="submit" className="btn pri" disabled={!isReady || save.isPending}>
            保存する
          </button>
        </div>
      </form>
    </Dialog>
  )
}
