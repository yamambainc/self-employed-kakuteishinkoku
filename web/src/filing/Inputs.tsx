import { useRef, useState, type ReactNode } from 'react'

import { filingApi, unwrap, type FilingSchemas } from '../api/client'
import { useFilingInputs, useLosses } from '../api/filing-hooks'
import { useCommand } from '../api/hooks'
import { ConfirmButton } from '../components/Confirm'
import { FormDialog, type FieldSpec, type Values } from '../components/FormDialog'
import { Dialog, ErrorNote, Field, Loading } from '../components/ui'
import { parseYen, yen } from '../format'
import { Questions } from './Confirmations'
import { LOSS_KINDS, useFiling } from './context'
import {
  BUSINESS,
  deduction,
  deductionName,
  FAMILY,
  incomeName,
  isPersonal,
  LOSS,
  otherIncome,
  RELATIONS,
  TAXPAYER,
} from './specs'
import { isSettingQuestion, type Tab } from './Year'

type Saved = FilingSchemas['RegisteredInput']
type Input = Saved['input']
type Of<T extends Input['type']> = { id: string; input: Extract<Input, { type: T }> } & Pick<
  Saved,
  'documents'
>
interface Editing {
  title: string
  note?: string
  type: Input['type'] | 'LOSS'
  id?: string
  fields: FieldSpec[]
  initial: Values
}
/** 証明書を付ける先。 */
type Target = { filing_input_id: string } | { loss_carryover_id: string }

const INPUTS = '/api/filing/v1/filing-years/{year}/filing-inputs'
const RELATION_NAMES = Object.fromEntries(RELATIONS)

/** 削除の前に示す、入力の内容。 */
function summary(x: Input): string {
  const yenOf = (label: string, amount: number | null | undefined) =>
    amount ? `${label} ${yen(amount)} 円` : ''
  switch (x.type) {
    case 'OTHER_INCOME':
      return [
        x.payer_name,
        yenOf('収入', x.revenue_amount),
        yenOf('経費など', x.expense_amount),
        yenOf('源泉徴収税額', x.withheld_amount),
      ]
        .filter(Boolean)
        .join('　')
    case 'DEDUCTION':
      return [deductionName(x), x.payee_name, yenOf('支払った額', x.amount)]
        .filter(Boolean)
        .join('　')
    case 'FAMILY':
      return [x.name, x.birth_date].join('　')
    default:
      return ''
  }
}

function useSaveInput() {
  const { year } = useFiling()
  return useCommand(({ id, body }: { id: string | undefined; body: Input }, key) =>
    unwrap(
      id
        ? filingApi.PUT(`${INPUTS}/{input_id}`, {
            params: { path: { year: year.year, input_id: id } },
            body,
          })
        : filingApi.POST(INPUTS, {
            params: { path: { year: year.year }, header: key },
            body,
          }),
    ),
  )
}

export function InputsTab({ go }: { go: (tab: Tab) => void }) {
  const { year, isOpen } = useFiling()
  const { data, error } = useFilingInputs(year.year)
  const losses = useLosses()
  const [editing, setEditing] = useState<Editing | null>(null)
  const [attaching, setAttaching] = useState<Target | null>(null)
  const save = useSaveInput()
  const saveLoss = useCommand((body: FilingSchemas['LossInput'], key) =>
    unwrap(filingApi.POST('/api/filing/v1/loss-carryovers', { params: { header: key }, body })),
  )
  const remove = useCommand((id: string) =>
    unwrap(
      filingApi.DELETE(`${INPUTS}/{input_id}`, {
        params: { path: { year: year.year, input_id: id } },
      }),
    ),
  )
  const removeLoss = useCommand((id: string) =>
    unwrap(
      filingApi.DELETE('/api/filing/v1/loss-carryovers/{loss_id}', {
        params: { path: { loss_id: id } },
      }),
    ),
  )
  if (error) return <ErrorNote error={error} />
  if (!data) return <Loading />

  const of = <T extends Input['type']>(type: T) =>
    data.items.filter((x) => x.input.type === type) as unknown as Of<T>[]
  const [taxpayer] = of('TAXPAYER')
  const [business] = of('BUSINESS')
  const incomes = of('OTHER_INCOME')
  const deductions = of('DEDUCTION')
  const family = of('FAMILY')
  const [prepayment] = of('PREPAYMENT')
  const unpaid = of('UNPAID_WITHHOLDING')
  const kinds = year.settings.income_kinds
  const hasSalary = kinds.includes('SALARY')
  const carried = (losses.data ?? []).filter((x) => x.origin_year < year.year)

  const edit = (next: Editing) => {
    save.reset()
    saveLoss.reset()
    setEditing(next)
  }
  const editTaxpayer = () => {
    const { refund_account: account, ...rest } = taxpayer?.input ?? { refund_account: null }
    edit({
      title: '申告する人',
      note: 'マイナンバーは入力しないでください。このツールには保存しません。',
      type: 'TAXPAYER',
      ...(taxpayer && { id: taxpayer.id }),
      fields: TAXPAYER,
      initial: { ...rest, ...account },
    })
  }
  const submit = (values: Values) => {
    if (!editing) return
    const done = { onSuccess: () => setEditing(null) }
    if (editing.type === 'LOSS') {
      saveLoss.mutate(values as unknown as FilingSchemas['LossInput'], done)
      return
    }
    let body: Record<string, unknown> = { type: editing.type, ...values }
    if (editing.type === 'TAXPAYER') {
      const { bank_name, branch_name, account_type, account_number, postal_symbol, ...rest } = body
      body = {
        ...rest,
        refund_account: bank_name
          ? { bank_name, branch_name, account_type, account_number, postal_symbol }
          : null,
      }
    }
    // 画面に無い、元にした売却の情報を残す
    if (editing.initial.source_asset) body.source_asset = editing.initial.source_asset
    save.mutate({ id: editing.id, body: body as unknown as Input }, done)
  }

  const actions = (
    id: string,
    title: string,
    type: Input['type'],
    fields: FieldSpec[],
    x: Input,
  ) => (
    <Actions
      name={title}
      detail={summary(x)}
      disabled={!isOpen || remove.isPending}
      onEdit={() => edit({ title, type, id, fields, initial: x as unknown as Values })}
      onRemove={() => remove.mutate(id)}
    />
  )
  const add = (label: string, next: Editing) => (
    <button type="button" className="btn s" disabled={!isOpen} onClick={() => edit(next)}>
      {label}
    </button>
  )

  return (
    <>
      <Questions title="対応していないものの確認" only={(code) => !isSettingQuestion(code)} />
      <ErrorNote error={remove.error ?? removeLoss.error} />

      <Section title="申告する人">
        <div className="row">
          {taxpayer ? (
            <span>
              {taxpayer.input.name}　{taxpayer.input.address}　{taxpayer.input.tax_office}税務署
            </span>
          ) : (
            <span className="tag wa">未入力</span>
          )}
          <button type="button" className="btn s" disabled={!isOpen} onClick={editTaxpayer}>
            申告する人を{taxpayer ? '変更' : '入力'}
          </button>
        </div>
        <div className="row" style={{ marginTop: 8 }}>
          <span>
            {business?.input.trade_name ?? <span className="sub">屋号や業種は未入力</span>}
          </span>
          <button
            type="button"
            className="btn s"
            disabled={!isOpen}
            onClick={() =>
              edit({
                title: '事業の情報',
                type: 'BUSINESS',
                ...(business && { id: business.id }),
                fields: BUSINESS,
                initial: business?.input ?? {},
              })
            }
          >
            事業の情報を{business ? '変更' : '入力'}
          </button>
        </div>
      </Section>

      {(kinds.length > 0 || data.suggestions.length > 0) && (
        <Section title="事業以外の所得">
          {incomes.length > 0 && (
            <table>
              <thead>
                <tr>
                  <th>種類</th>
                  <th>支払者</th>
                  <th className="n">収入</th>
                  <th className="n">経費など</th>
                  <th className="n">源泉徴収税額</th>
                  <th>書類</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {incomes.map(({ id, input: x, documents }) => (
                  <tr key={id}>
                    <td>
                      {incomeName(x.kind)}
                      {data.outdated_input_ids.includes(id) && (
                        <span className="tag wa" style={{ marginLeft: 8 }}>
                          決算の売却が変わりました
                        </span>
                      )}
                    </td>
                    <td>{x.payer_name === '' ? x.description : x.payer_name}</td>
                    <td className="n">{yen(x.revenue_amount)}</td>
                    <td className="n">{yen(x.expense_amount)}</td>
                    <td className="n">{yen(x.withheld_amount)}</td>
                    <td>
                      <Files
                        documents={documents}
                        onAttach={() => setAttaching({ filing_input_id: id })}
                      />
                    </td>
                    <td className="n">
                      {actions(id, incomeName(x.kind), 'OTHER_INCOME', otherIncome(kinds), x)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {data.suggestions.map((s) => (
            <div key={s.input.description} className="pick">
              <b>{s.input.description}</b>
              <span className="sub sm">
                決算の固定資産の売却　{yen(s.input.revenue_amount)} 円
                {!kinds.includes('TRANSFER') &&
                  '。登録するには、設定で「総合課税の譲渡」を選んでください'}
              </span>
              <span className="grow" />
              <button
                type="button"
                className="btn s pri"
                disabled={!isOpen || !kinds.includes('TRANSFER')}
                onClick={() =>
                  edit({
                    title: '固定資産の売却',
                    type: 'OTHER_INCOME',
                    ...(s.changed_input_id && { id: s.changed_input_id }),
                    fields: otherIncome(kinds),
                    initial: s.input as unknown as Values,
                  })
                }
              >
                {s.changed_input_id ? '新しい内容に直す' : 'この内容で登録する'}
              </button>
            </div>
          ))}
          {kinds.length > 0 && (
            <p>
              {add('所得を足す', {
                title: '事業以外の所得',
                type: 'OTHER_INCOME',
                fields: otherIncome(kinds),
                initial: { kind: kinds.length === 1 ? kinds[0] : '', is_through_broker: true },
              })}
            </p>
          )}
        </Section>
      )}

      <Section title="所得控除">
        {deductions.length > 0 && (
          <table>
            <thead>
              <tr>
                <th>種類</th>
                <th>支払先、保険料の種類</th>
                <th className="n">支払った額</th>
                <th>証明書</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {deductions.map(({ id, input: x, documents }) => (
                <tr key={id}>
                  <td>{deductionName(x)}</td>
                  <td>{x.payee_name}</td>
                  <td className="n">
                    {!isPersonal(x.kind) && (
                      <Amount
                        key={x.amount}
                        label={`${deductionName(x)} ${x.payee_name}の額`}
                        value={x.amount}
                        disabled={!isOpen}
                        onSave={(amount) => save.mutate({ id, body: { ...x, amount } })}
                      />
                    )}
                  </td>
                  <td>
                    <Files
                      documents={documents}
                      onAttach={() => setAttaching({ filing_input_id: id })}
                    />
                  </td>
                  <td className="n">
                    {actions(id, deductionName(x), 'DEDUCTION', deduction(hasSalary), x)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p>
          {add('控除を足す', {
            title: '所得控除',
            type: 'DEDUCTION',
            fields: deduction(hasSalary),
            initial: {},
          })}{' '}
          <span className="sub sm">基礎控除は、入力しなくても計算します。</span>
        </p>
      </Section>

      <Section title="家族">
        {family.length > 0 && (
          <table>
            <thead>
              <tr>
                <th>氏名</th>
                <th>関係</th>
                <th>生年月日</th>
                <th className="n">合計所得金額</th>
                <th />
                <th />
              </tr>
            </thead>
            <tbody>
              {family.map(({ id, input: x }) => (
                <tr key={id}>
                  <td>{x.name}</td>
                  <td>{x.relation_name ? x.relation_name : RELATION_NAMES[x.relation]}</td>
                  <td>{x.birth_date}</td>
                  <td className="n">
                    {x.income_amount == null ? (
                      <span className="tag wa">未入力</span>
                    ) : (
                      yen(x.income_amount)
                    )}
                  </td>
                  <td>{x.is_family_employee && <span className="tag">事業専従者</span>}</td>
                  <td className="n">{actions(id, x.name, 'FAMILY', FAMILY, x)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p>
          {add('家族を足す', {
            title: '家族',
            note: '生計を一にする配偶者、親族、事業専従者を入力します。',
            type: 'FAMILY',
            fields: FAMILY,
            initial: { disability: 'NONE', lives_together: true },
          })}
        </p>
      </Section>

      <Section title="予定納税と、前年までの損失">
        <div className="row">
          <span className="lb">予定納税額</span>
          <Amount
            key={prepayment?.input.amount ?? 0}
            label="予定納税額"
            value={prepayment?.input.amount ?? 0}
            disabled={!isOpen}
            onSave={(amount) =>
              save.mutate({ id: prepayment?.id, body: { type: 'PREPAYMENT', amount } })
            }
          />
          <span className="sub sm">納めた額ではなく、税務署から通知された額</span>
        </div>
        <div className="row" style={{ marginTop: 10 }}>
          <span className="lb">繰り越した損失</span>
          {carried.length === 0 && <span>なし</span>}
          {add('登録する', {
            title: '前年までの損失',
            note: '前年までの申告書の控えを見て、差し引けずに残っている額を入力します。',
            type: 'LOSS',
            fields: LOSS,
            initial: { origin_year: year.year - 1, origin_return_type: 'BLUE' },
          })}
        </div>
        <ErrorNote error={losses.error} />
        {carried.length > 0 && (
          <table>
            <thead>
              <tr>
                <th>年分</th>
                <th>種類</th>
                <th className="n">繰り越した額</th>
                <th className="n">残り</th>
                <th>差し引ける最後の年分</th>
                <th>申告書の控え</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {carried.map((x) => (
                <tr key={x.id}>
                  <td>{x.origin_year}</td>
                  <td>{LOSS_KINDS[x.kind]}</td>
                  <td className="n">{yen(x.amount)}</td>
                  <td className="n">{yen(x.remaining_amount)}</td>
                  <td>
                    {x.last_year}
                    {x.last_year < year.year && (
                      <span className="tag wa" style={{ marginLeft: 8 }}>
                        期限切れ
                      </span>
                    )}
                  </td>
                  <td>
                    <Files
                      documents={x.documents}
                      onAttach={() => setAttaching({ loss_carryover_id: x.id })}
                    />
                  </td>
                  <td className="n">
                    {x.source === 'ENTERED' && (
                      <ConfirmButton
                        label="取り消す"
                        name={`${x.origin_year} 年分の${LOSS_KINDS[x.kind]}を取り消す`}
                        disabled={!isOpen || removeLoss.isPending}
                        onConfirm={() => removeLoss.mutate(x.id)}
                      >
                        <b>
                          {x.origin_year} 年分の{LOSS_KINDS[x.kind]}
                        </b>
                        <p>繰り越した額 {yen(x.amount)} 円</p>
                      </ConfirmButton>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Section>

      {data.withholdings.some((w) => w.unpaid_amount > 0) && (
        <Section title="未納付の源泉徴収税額">
          <p className="sub">
            決算のときに、まだ入金の無かった報酬の分です。決算の後に入金があれば、残っている額に直します。
          </p>
          <table>
            <thead>
              <tr>
                <th>支払者</th>
                <th className="n">源泉徴収税額</th>
                <th className="n">決算の未納付</th>
                <th className="n">今の未納付</th>
              </tr>
            </thead>
            <tbody>
              {data.withholdings
                .filter((w) => w.unpaid_amount > 0)
                .map((w) => {
                  const row = unpaid.find((x) => x.input.partner_ref === w.partner_ref)
                  const value = row?.input.remaining_amount ?? w.unpaid_amount
                  return (
                    <tr key={w.partner_ref}>
                      <td>{w.partner_name}</td>
                      <td className="n">{yen(w.withheld_amount)}</td>
                      <td className="n">{yen(w.unpaid_amount)}</td>
                      <td className="n">
                        <Amount
                          key={value}
                          label={`${w.partner_name}の今の未納付`}
                          value={value}
                          disabled={!isOpen}
                          onSave={(remaining_amount) =>
                            save.mutate({
                              id: row?.id,
                              body: {
                                type: 'UNPAID_WITHHOLDING',
                                partner_ref: w.partner_ref,
                                remaining_amount,
                              },
                            })
                          }
                        />
                      </td>
                    </tr>
                  )
                })}
            </tbody>
          </table>
        </Section>
      )}
      {!editing && <ErrorNote error={save.error} />}
      <div className="row end" style={{ marginTop: 16 }}>
        <button type="button" className="btn pri" onClick={() => go('calculation')}>
          計算の確認へ
        </button>
      </div>

      {editing && (
        <FormDialog
          key={editing.id ?? editing.title}
          title={editing.title}
          note={editing.note}
          fields={editing.fields}
          initial={editing.initial}
          pending={save.isPending || saveLoss.isPending}
          error={editing.type === 'LOSS' ? saveLoss.error : save.error}
          onClose={() => setEditing(null)}
          onSubmit={submit}
        />
      )}
      {attaching && <AttachDialog target={attaching} onClose={() => setAttaching(null)} />}
    </>
  )
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title}>
      <h2>{title}</h2>
      {children}
    </section>
  )
}

function Actions({
  name,
  detail,
  disabled,
  onEdit,
  onRemove,
}: {
  name: string
  /** 消える内容。 */
  detail: string
  disabled: boolean
  onEdit: () => void
  onRemove: () => void
}) {
  return (
    <>
      <button
        type="button"
        className="btn s"
        aria-label={`${name}を変更`}
        disabled={disabled}
        onClick={onEdit}
      >
        変更
      </button>{' '}
      <ConfirmButton label="削除" name={`${name}を削除`} disabled={disabled} onConfirm={onRemove}>
        <b>{name}</b>
        {detail && <p>{detail}</p>}
      </ConfirmButton>
    </>
  )
}

/** 欄から離れるか Enter を押すと保存する、金額の欄。 */
function Amount({
  label,
  value,
  disabled,
  onSave,
}: {
  label: string
  value: number
  disabled: boolean
  onSave: (value: number) => void
}) {
  const [text, setText] = useState(yen(value))
  const amount = parseYen(text)
  const commit = () => {
    if (amount !== null && amount !== value) onSave(amount)
  }
  return (
    <input
      className="in num"
      style={{ width: 120 }}
      inputMode="numeric"
      aria-label={label}
      aria-invalid={amount === null}
      disabled={disabled}
      value={text}
      onChange={(e) => setText(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (e.key === 'Enter') commit()
      }}
    />
  )
}

function Files({
  documents,
  onAttach,
}: {
  documents: FilingSchemas['DocumentRef'][]
  onAttach: () => void
}) {
  const { isOpen } = useFiling()
  return (
    <span className="row">
      {documents.map((d) => (
        <a
          key={d.id}
          href={`/api/filing/v1/documents/${d.id}/content`}
          {...(d.can_preview && { target: '_blank', rel: 'noreferrer' })}
        >
          {d.file_name}
          {d.file_lost_at && '（ファイルなし）'}
        </a>
      ))}
      {documents.length === 0 && (
        <button type="button" className="btn s" disabled={!isOpen} onClick={onAttach}>
          ファイルを付ける
        </button>
      )}
    </span>
  )
}

function AttachDialog({ target, onClose }: { target: Target; onClose: () => void }) {
  const file = useRef<HTMLInputElement>(null)
  const [received, setReceived] = useState<'ELECTRONIC' | 'PAPER_COPY'>('ELECTRONIC')
  const save = useCommand((input: { file: File; received: string } & Target, key) => {
    const { file: content, received: received_as, ...link } = input
    return unwrap(
      filingApi.POST('/api/filing/v1/documents', {
        params: { header: key },
        body: { file: '', received_as: received_as as 'ELECTRONIC', kind: 'CERTIFICATE', ...link },
        bodySerializer: () => {
          const form = new FormData()
          form.append('file', content)
          form.append('received_as', received_as)
          for (const [name, value] of Object.entries(link)) form.append(name, value)
          return form
        },
      }),
    )
  })
  return (
    <Dialog title="ファイルを付ける" onClose={onClose}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          const chosen = file.current?.files?.[0]
          if (chosen) save.mutate({ file: chosen, received, ...target }, { onSuccess: onClose })
        }}
      >
        <p>マイナンバーの写った書類は、番号を隠してから付けてください。</p>
        <Field label="ファイル（PDF、画像など）">
          <input ref={file} type="file" className="in" required />
        </Field>
        <div className="row" role="radiogroup" aria-label="受け取り方" style={{ marginTop: 10 }}>
          {(
            [
              ['ELECTRONIC', '電子データで受け取った'],
              ['PAPER_COPY', '紙を写した'],
            ] as const
          ).map(([value, label]) => (
            <label key={value} className="plain">
              <input
                type="radio"
                name="received"
                checked={received === value}
                onChange={() => setReceived(value)}
              />
              {label}
            </label>
          ))}
        </div>
        <ErrorNote error={save.error} />
        <div className="row end" style={{ marginTop: 14 }}>
          <button type="button" className="btn" onClick={onClose}>
            やめる
          </button>
          <button type="submit" className="btn pri" disabled={save.isPending}>
            付ける
          </button>
        </div>
      </form>
    </Dialog>
  )
}
