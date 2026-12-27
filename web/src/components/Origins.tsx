import type { Schemas } from '../api/client'

/** 明細のもとになった、取込元のファイルと行。 */
export function Origins({ origins }: { origins: Schemas['LineOrigin'][] }) {
  return (
    <>
      {origins.map((x) => (
        <span key={x.document_id + String(x.row_no)}>
          <a href={`/api/books/v1/documents/${x.document_id}/content`}>{x.file_name}</a> の{' '}
          {x.row_no} 行目{' '}
        </span>
      ))}
    </>
  )
}
