import { api, unwrap, type Schemas } from '../api/client'
import { useCommand, useConfirmations } from '../api/hooks'
import { ErrorNote } from '../components/ui'
import { useYear } from '../year'

type Input = Schemas['ConfirmationInput']

const YES_NO: [Input['answer'], string][] = [
  ['YES', 'はい'],
  ['NO', 'いいえ'],
]
const EXISTS: [Input['answer'], string][] = [
  ['NONE', 'ない'],
  ['EXISTS', 'ある'],
]

/** 利用者だけが判断できることの確認。 */
export function ConfirmationList() {
  const { year, isOpen } = useYear()
  const { data = [], error } = useConfirmations(year.year)
  const save = useCommand((input: Input, key) =>
    unwrap(
      api.POST('/api/books/v1/fiscal-years/{year}/confirmations', {
        params: { path: { year: year.year }, header: key },
        body: input,
      }),
    ),
  )
  const missing = data.filter((x) => x.is_required && x.answer === null).length
  return (
    <section aria-label="確認が要ること">
      <h2>確認が要ること</h2>
      <ErrorNote error={error} />
      <table>
        <tbody>
          {data.map((x) => (
            <tr key={x.code}>
              <td>{x.question}</td>
              <td className="n" style={{ width: 80 }}>
                {x.answer === null && <span className="tag wa">未回答</span>}
              </td>
              <td style={{ width: 200 }}>
                <span className="row" role="radiogroup" aria-label={x.question}>
                  {(x.code === 'OTHER_TAXABLE_SALES' ? EXISTS : YES_NO).map(([answer, label]) => (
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
          答えていない確認が {missing} つあります。答えるまで、決算を締められません。
        </div>
      )}
      {data.some((x) => x.answer === 'EXISTS') && (
        <div className="note wa">
          帳簿に無い課税売上げがあると、消費税の納税義務と納付額を、このツールでは計算できません。
        </div>
      )}
    </section>
  )
}
