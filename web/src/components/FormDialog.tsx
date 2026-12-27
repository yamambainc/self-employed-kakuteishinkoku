import { useState } from 'react'

import { toApiError } from '../api/client'
import { parseYen, yen } from '../format'
import { Dialog, ErrorNote, Field } from './ui'

type Raw = string | number | boolean | null | undefined
export type Values = Record<string, Raw>

/** 入力欄 1 つの定義。 */
export interface FieldSpec {
  name: string
  label: string
  type: 'text' | 'yen' | 'number' | 'date' | 'check' | 'select' | 'area'
  options?: [string, string][]
  required?: boolean
  /** 空のとき、0 でなく「無い」として送る。 */
  nullable?: boolean
  /** ほかの欄の値によって、使わない欄を隠す。 */
  when?: (values: Record<string, string>) => boolean
  placeholder?: string
  full?: boolean
  hint?: string
  /** 番号や記号。全角で入力しても、半角にして送る。 */
  isCode?: boolean
}

const toText = (value: Raw, type: FieldSpec['type']): string => {
  if (value === null || value === undefined) return ''
  if (type === 'check') return value ? '1' : ''
  return type === 'yen' ? yen(Number(value)) : String(value)
}

function toRaw(text: string, f: FieldSpec): Raw {
  const plain = f.isCode ? text.normalize('NFKC').trim() : text.trim()
  if (f.type === 'check') return text === '1'
  if (plain === '') return f.nullable ? null : f.type === 'yen' || f.type === 'number' ? 0 : ''
  if (f.type === 'yen') return parseYen(plain)
  return f.type === 'number' ? Number(plain) : plain
}

/** 欄の定義から作る、登録と変更のダイアログ。使わない欄は送らない。 */
export function FormDialog({
  title,
  note,
  fields,
  initial,
  pending,
  error,
  onClose,
  onSubmit,
}: {
  title: string
  note?: string | undefined
  fields: FieldSpec[]
  initial: Values
  pending: boolean
  error: unknown
  onClose: () => void
  onSubmit: (values: Values) => void
}) {
  const [values, setValues] = useState(() =>
    Object.fromEntries(fields.map((f) => [f.name, toText(initial[f.name], f.type)])),
  )
  const shown = fields.filter((f) => f.when?.(values) ?? true)
  const at = (f: FieldSpec) => values[f.name] ?? ''
  const isReady = shown.every((f) => {
    if (f.type === 'check') return !f.required || at(f) === '1'
    if (at(f).trim() === '') return !f.required
    return f.type !== 'yen' || parseYen(at(f)) !== null
  })
  const body = error ? toApiError(error).body : null
  return (
    <Dialog title={title} onClose={onClose} wide>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          onSubmit(Object.fromEntries(shown.map((f) => [f.name, toRaw(at(f), f)])))
        }}
      >
        {note && <p className="sub">{note}</p>}
        <div className="fields">
          {shown.map((f) => {
            const set = (value: string) => setValues({ ...values, [f.name]: value })
            const label = f.required || f.type === 'check' ? f.label : `${f.label}（無ければ空）`
            if (f.type === 'check')
              return (
                <label key={f.name} className="plain full">
                  <input
                    type="checkbox"
                    checked={at(f) === '1'}
                    onChange={(e) => set(e.target.checked ? '1' : '')}
                  />
                  {f.label}
                </label>
              )
            return (
              <div key={f.name} className={f.full ? 'full' : ''}>
                <Field
                  label={f.type === 'select' ? f.label : label}
                  error={body?.errors.find((e) => e.pointer.endsWith(`/${f.name}`))?.detail}
                >
                  {f.type === 'select' ? (
                    <select
                      className="in"
                      required={f.required}
                      value={at(f)}
                      onChange={(e) => set(e.target.value)}
                    >
                      <option value="">{f.required ? '選んでください' : 'なし'}</option>
                      {f.options?.map(([value, name]) => (
                        <option key={value} value={value}>
                          {name}
                        </option>
                      ))}
                    </select>
                  ) : f.type === 'area' ? (
                    <textarea
                      className="in"
                      rows={3}
                      value={at(f)}
                      onChange={(e) => set(e.target.value)}
                    />
                  ) : (
                    <input
                      className={f.type === 'yen' || f.type === 'number' ? 'in num' : 'in'}
                      type={f.type === 'date' ? 'date' : 'text'}
                      inputMode={f.type === 'yen' || f.type === 'number' ? 'numeric' : undefined}
                      required={f.required}
                      placeholder={f.placeholder}
                      value={at(f)}
                      onChange={(e) => set(e.target.value)}
                    />
                  )}
                </Field>
                {f.hint && <span className="sub sm">{f.hint}</span>}
              </div>
            )
          })}
        </div>
        <ErrorNote error={error} />
        <div className="row end" style={{ marginTop: 14 }}>
          <button type="button" className="btn" onClick={onClose}>
            やめる
          </button>
          <button type="submit" className="btn pri" disabled={!isReady || pending}>
            保存する
          </button>
        </div>
      </form>
    </Dialog>
  )
}
