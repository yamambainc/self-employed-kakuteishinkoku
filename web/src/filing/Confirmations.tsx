import { filingApi, unwrap, type FilingSchemas } from '../api/client'
import { useFilingConfirmations } from '../api/filing-hooks'
import { useCommand } from '../api/hooks'
import { ErrorNote } from '../components/ui'
import { useFiling } from './context'

type Input = FilingSchemas['ConfirmationInput']

const choices = (code: string): [Input['answer'], string][] => {
  if (code === 'UNSUPPORTED_TAX_CREDIT' || code === 'UNSUPPORTED_DEDUCTION')
    return [
      ['NONE', '受けない'],
      ['EXISTS', '受ける'],
    ]
  if (code.startsWith('UNSUPPORTED'))
    return [
      ['NONE', 'ない'],
      ['EXISTS', 'ある'],
    ]
  return [
    ['YES', 'はい'],
    ['NO', 'いいえ'],
  ]
}

/** 利用者だけが判断できることの確認。 */
export function Questions({ title, only }: { title: string; only: (code: string) => boolean }) {
  const { year, isOpen } = useFiling()
  const { data = [], error } = useFilingConfirmations(year.year)
  const save = useCommand((input: Input, key) =>
    unwrap(
      filingApi.POST('/api/filing/v1/filing-years/{year}/confirmations', {
        params: { path: { year: year.year }, header: key },
        body: input,
      }),
    ),
  )
  const items = data.filter((x) => only(x.code))
  if (items.length === 0 && !error) return null
  const missing = items.filter((x) => x.answer === null).length
  const refused = items.filter((x) => x.answer !== null && x.is_blocking).length
  return (
    <section aria-label={title}>
      <h2>{title}</h2>
      <ErrorNote error={error} />
      <table>
        <tbody>
          {items.map((x) => (
            <tr key={x.code}>
              <td>{x.question}</td>
              <td className="n" style={{ width: 80 }}>
                {x.answer === null && <span className="tag wa">未回答</span>}
              </td>
              <td style={{ width: 220 }}>
                <span className="row" role="radiogroup" aria-label={x.question}>
                  {choices(x.code).map(([answer, label]) => (
                    <label key={answer} className="plain">
                      <input
                        type="radio"
                        name={x.code}
                        checked={x.answer === answer}
                        disabled={!isOpen || save.isPending}
                        onChange={() => save.mutate({ code: x.code, answer })}
                      />
                      {label}
                    </label>
                  ))}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <ErrorNote error={save.error} />
      {missing > 0 && (
        <div className="note wa">
          答えていない確認が {missing} つあります。答えるまで、申告を確定できません。
        </div>
      )}
      {refused > 0 && (
        <div className="note wa">
          このままでは、申告を確定できません。このツールが対応していないものがあるか、条件を満たしていない答えがあります。
        </div>
      )}
    </section>
  )
}
