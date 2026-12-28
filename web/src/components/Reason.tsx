import { useState } from 'react'

import { Dialog, ErrorNote, Field } from './ui'

/** 理由を書いて取り消す。 */
export function ReasonDialog({
  title,
  text,
  submit = '取り消す',
  label = '取り消しの理由（必須）',
  placeholder,
  pending,
  error,
  onClose,
  onSubmit,
}: {
  title: string
  text: string
  submit?: string
  label?: string
  placeholder?: string
  pending: boolean
  error: unknown
  onClose: () => void
  onSubmit: (reason: string) => void
}) {
  const [reason, setReason] = useState('')
  return (
    <Dialog title={title} onClose={onClose}>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          onSubmit(reason.trim())
        }}
      >
        <p>{text}</p>
        <Field label={label}>
          <input
            className="in"
            required
            maxLength={200}
            placeholder={placeholder}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </Field>
        <ErrorNote error={error} />
        <div className="row end" style={{ marginTop: 14 }}>
          <button type="button" className="btn" onClick={onClose}>
            やめる
          </button>
          <button type="submit" className="btn pri" disabled={!reason.trim() || pending}>
            {submit}
          </button>
        </div>
      </form>
    </Dialog>
  )
}
