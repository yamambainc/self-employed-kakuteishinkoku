import createClient from 'openapi-fetch'

import type { components, paths } from './books'
import type { components as ExportComponents, paths as ExportPaths } from './export'
import type { components as FilingComponents, paths as FilingPaths } from './filing'

export type Schemas = components['schemas']
export type FilingSchemas = FilingComponents['schemas']
export type ExportSchemas = ExportComponents['schemas']
export type Problem = Schemas['ProblemBody']

/** API が返したエラー。body.code で種類を見分ける。 */
export class ApiError extends Error {
  readonly body: Problem

  constructor(body: Problem) {
    super(body.title)
    this.body = body
  }

  /** 画面の入力欄に対応する誤り。 */
  at(pointer: string): string | undefined {
    return this.body.errors.find((e) => e.pointer === pointer)?.detail
  }
}

export const api = createClient<paths>({ baseUrl: '/', headers: { 'X-Actor': 'ui' } })
export const filingApi = createClient<FilingPaths>({ baseUrl: '/', headers: { 'X-Actor': 'ui' } })

export const exportApi = createClient<ExportPaths>({ baseUrl: '/', headers: { 'X-Actor': 'ui' } })

const OFFLINE: Problem = {
  type: '/problems/service-unavailable',
  title: 'サービスに接続できません。起動しているか確かめてください',
  status: 502,
  code: 'service_unavailable',
  errors: [],
}

function isProblem(value: unknown): value is Problem {
  return typeof value === 'object' && value !== null && 'code' in value && 'title' in value
}

/** openapi-fetch の結果から、本体を取り出す。エラーは ApiError にする。 */
export async function unwrap<T>(
  call: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await call
  if (response.ok && data !== undefined) return data
  throw new ApiError(isProblem(error) ? error : { ...OFFLINE, status: response.status })
}

export function toApiError(error: unknown): ApiError {
  return error instanceof ApiError ? error : new ApiError(OFFLINE)
}
