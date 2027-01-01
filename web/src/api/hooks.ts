import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef } from 'react'

import { api, ApiError, filingApi, unwrap, type Schemas } from './client'

type Query<P extends keyof import('./books').paths> = import('./books').paths[P] extends {
  get: { parameters: { query?: infer Q } }
}
  ? NonNullable<Q>
  : never

/** 一覧の上限。1 回で足りない分は、続きを読む。 */
const PAGE = 200

/** cursor をたどって、一覧の全体を読む。1 年分の件数を想定する。 */
async function readAll<P extends { items: unknown[]; next_cursor: string | null }>(
  read: (cursor: string | undefined) => Promise<P>,
): Promise<P> {
  const first = await read(undefined)
  const items = [...first.items]
  let cursor = first.next_cursor
  while (cursor) {
    const next = await read(cursor)
    items.push(...next.items)
    cursor = next.next_cursor
  }
  return { ...first, items, next_cursor: null }
}

export const useYears = () =>
  useQuery({
    queryKey: ['years'],
    queryFn: () => unwrap(api.GET('/api/books/v1/fiscal-years')),
  })

export const useOpening = (year: number) =>
  useQuery({
    queryKey: ['opening', year],
    queryFn: () =>
      unwrap(
        api.GET('/api/books/v1/fiscal-years/{year}/opening-balances', {
          params: { path: { year } },
        }),
      ),
  })

export const useAccounts = () =>
  useQuery({
    queryKey: ['accounts'],
    queryFn: async () => (await unwrap(api.GET('/api/books/v1/accounts'))).items,
  })

export const useReportLines = () =>
  useQuery({
    queryKey: ['report-lines'],
    queryFn: async () => (await unwrap(api.GET('/api/books/v1/report-lines'))).items,
  })

export const useTaxCategories = () =>
  useQuery({
    queryKey: ['tax-categories'],
    queryFn: async () => (await unwrap(api.GET('/api/books/v1/tax-categories'))).items,
  })

export const usePartners = () =>
  useQuery({
    queryKey: ['partners'],
    queryFn: async () => (await unwrap(api.GET('/api/books/v1/partners'))).items,
  })

export const useRules = () =>
  useQuery({
    queryKey: ['rules'],
    queryFn: async () => (await unwrap(api.GET('/api/books/v1/posting-rules'))).items,
  })

export const useSources = () =>
  useQuery({
    queryKey: ['sources'],
    queryFn: async () => (await unwrap(api.GET('/api/books/v1/import-sources'))).items,
  })

export const useImports = () =>
  useQuery({
    queryKey: ['imports'],
    queryFn: () =>
      readAll((cursor) =>
        unwrap(
          api.GET('/api/books/v1/imports', { params: { query: { limit: PAGE, ...on(cursor) } } }),
        ),
      ),
  })

export const useTransactions = (query: Query<'/api/books/v1/transactions'>, enabled = true) =>
  useQuery({
    queryKey: ['transactions', query],
    enabled,
    placeholderData: keepPreviousData,
    queryFn: () =>
      readAll((cursor) =>
        unwrap(
          api.GET('/api/books/v1/transactions', {
            params: { query: { ...query, limit: PAGE, ...on(cursor) } },
          }),
        ),
      ),
  })

type GroupQuery = Query<'/api/books/v1/transaction-groups'>

/** 相手の名前ごとの、未仕訳の取引。 */
export const useTransactionGroups = (query: GroupQuery, enabled = true) =>
  useQuery({
    queryKey: ['transaction-groups', query],
    enabled,
    placeholderData: keepPreviousData,
    queryFn: () => unwrap(api.GET('/api/books/v1/transaction-groups', { params: { query } })),
  })

export const useTransactionGroup = (
  query: Query<'/api/books/v1/transaction-groups/transactions'>,
) =>
  useQuery({
    queryKey: ['transaction-group', query],
    queryFn: () =>
      unwrap(api.GET('/api/books/v1/transaction-groups/transactions', { params: { query } })),
  })

/** 件数だけを読む。 */
export const useTransactionCounts = (year: number | undefined) =>
  useQuery({
    queryKey: ['transactions', 'counts', year],
    enabled: year !== undefined,
    queryFn: async () =>
      (
        await unwrap(
          api.GET('/api/books/v1/transactions', {
            params: { query: { from: `${year ?? 0}-01-01`, to: `${year ?? 0}-12-31`, limit: 1 } },
          }),
        )
      ).counts,
  })

export const useSuggestions = (id: string, enabled = true) =>
  useQuery({
    enabled,
    queryKey: ['suggestions', id],
    queryFn: () =>
      unwrap(
        api.GET('/api/books/v1/transactions/{transaction_id}/suggestions', {
          params: { path: { transaction_id: id } },
        }),
      ),
  })

type LinkQuery = Query<'/api/books/v1/source-lines/{line_id}/link-candidates'>

/** 利用明細に結び付ける取引の候補。合いそうなものから並ぶ。 */
export const useLinkCandidates = (lineId: string, query: LinkQuery) =>
  useQuery({
    queryKey: ['link-candidates', lineId, query],
    placeholderData: keepPreviousData,
    queryFn: async () =>
      (
        await unwrap(
          api.GET('/api/books/v1/source-lines/{line_id}/link-candidates', {
            params: { path: { line_id: lineId }, query },
          }),
        )
      ).items,
  })

export const useSourceLines = (query: Query<'/api/books/v1/source-lines'>) =>
  useQuery({
    queryKey: ['source-lines', query],
    placeholderData: keepPreviousData,
    queryFn: () =>
      readAll((cursor) =>
        unwrap(
          api.GET('/api/books/v1/source-lines', {
            params: { query: { ...query, limit: PAGE, ...on(cursor) } },
          }),
        ),
      ),
  })

export const useEntries = (query: Query<'/api/books/v1/journal-entries'>) =>
  useQuery({
    queryKey: ['entries', query],
    placeholderData: keepPreviousData,
    queryFn: () =>
      readAll((cursor) =>
        unwrap(
          api.GET('/api/books/v1/journal-entries', {
            params: { query: { ...query, limit: PAGE, ...on(cursor) } },
          }),
        ),
      ),
  })

export const useEntryCount = (query: Query<'/api/books/v1/journal-entries'>) =>
  useQuery({
    queryKey: ['entries', 'count', query],
    queryFn: async () =>
      (
        await unwrap(
          api.GET('/api/books/v1/journal-entries', { params: { query: { ...query, limit: 1 } } }),
        )
      ).total,
  })

export const useEntry = (id: string | undefined) =>
  useQuery({
    queryKey: ['entry', id],
    enabled: id !== undefined,
    queryFn: () =>
      unwrap(
        api.GET('/api/books/v1/journal-entries/{entry_id}', {
          params: { path: { entry_id: id ?? '' } },
        }),
      ),
  })

const REVERSAL_CHECK = 'reversal-check'

/** ほかの画面での変更を見つけたときに、一覧などを読み直す。見つけた確認は、やり直さない。 */
export function useReload() {
  const client = useQueryClient()
  return () => void client.invalidateQueries({ predicate: (q) => q.queryKey[0] !== REVERSAL_CHECK })
}

/** まとめて取り消せない仕訳と、未仕訳に戻る取引の数。 */
export const useReversalCheck = (entryIds: string[], enabled: boolean) =>
  useQuery({
    queryKey: [REVERSAL_CHECK, entryIds],
    enabled: enabled && entryIds.length > 0,
    queryFn: () =>
      unwrap(
        api.POST('/api/books/v1/journal-entries/bulk-reversal/check', {
          body: { entry_ids: entryIds },
        }),
      ),
  })

export const useDocuments = (query: Query<'/api/books/v1/documents'>) =>
  useQuery({
    queryKey: ['documents', query],
    placeholderData: keepPreviousData,
    queryFn: () =>
      readAll((cursor) =>
        unwrap(
          api.GET('/api/books/v1/documents', {
            params: { query: { ...query, limit: PAGE, ...on(cursor) } },
          }),
        ),
      ),
  })

/** 証憑を結び付ける仕訳の候補。合いそうなものから並ぶ。 */
export const useDocumentCandidates = (
  query: Query<'/api/books/v1/journal-entries/document-candidates'>,
) =>
  useQuery({
    queryKey: ['document-candidates', query],
    placeholderData: keepPreviousData,
    queryFn: () =>
      unwrap(api.GET('/api/books/v1/journal-entries/document-candidates', { params: { query } })),
  })

/** 年分の中の、明細の無い期間と、直し方。 */
export const useStatementGaps = (year: number) =>
  useQuery({
    queryKey: ['statement-gaps', year],
    queryFn: async () =>
      (
        await unwrap(
          api.GET('/api/books/v1/fiscal-years/{year}/statement-gaps', {
            params: { path: { year } },
          }),
        )
      ).items,
  })

/** 固定資産かを確かめていない、額の大きい経費。 */
export const useAssetCandidates = (year: number) =>
  useQuery({
    queryKey: ['asset-candidates', year],
    queryFn: async () =>
      (
        await unwrap(
          api.GET('/api/books/v1/fiscal-years/{year}/asset-candidates', {
            params: { path: { year } },
          }),
        )
      ).items,
  })

export const useTransaction = (id: string) =>
  useQuery({
    queryKey: ['transaction', id],
    queryFn: () =>
      unwrap(
        api.GET('/api/books/v1/transactions/{transaction_id}', {
          params: { path: { transaction_id: id } },
        }),
      ),
  })

export const useInvoices = (query: Query<'/api/books/v1/invoices'>, enabled = true) =>
  useQuery({
    queryKey: ['invoices', query],
    enabled,
    placeholderData: keepPreviousData,
    queryFn: () => unwrap(api.GET('/api/books/v1/invoices', { params: { query } })),
  })

export const useInvoice = (id: string) =>
  useQuery({
    queryKey: ['invoice', id],
    queryFn: () =>
      unwrap(
        api.GET('/api/books/v1/invoices/{invoice_id}', { params: { path: { invoice_id: id } } }),
      ),
  })

export const useReceipts = () =>
  useQuery({
    queryKey: ['receipts'],
    queryFn: () => unwrap(api.GET('/api/books/v1/settlements/receipts')),
  })

export const useSettlementCandidates = (id: string) =>
  useQuery({
    queryKey: ['settlement-candidates', id],
    queryFn: () =>
      unwrap(
        api.GET('/api/books/v1/transactions/{transaction_id}/settlement-suggestions', {
          params: { path: { transaction_id: id } },
        }),
      ),
  })

/** 消込で作られる仕訳を、登録せずに求める。 */
export const useSettlementPreview = (body: Schemas['SettlementInput'], enabled: boolean) =>
  useQuery({
    queryKey: ['settlement-preview', body],
    enabled,
    queryFn: () =>
      unwrap(
        api.POST('/api/books/v1/settlements', {
          params: { header: { 'idempotency-key': crypto.randomUUID() }, query: { dry_run: true } },
          body,
        }),
      ),
  })

export const useWithholdings = (year: number) =>
  useQuery({
    queryKey: ['withholdings', year],
    queryFn: () =>
      unwrap(
        api.GET('/api/books/v1/fiscal-years/{year}/withholdings', { params: { path: { year } } }),
      ),
  })

export const useOpenLiabilities = (enabled: boolean) =>
  useQuery({
    queryKey: ['open-liabilities'],
    enabled,
    queryFn: async () => (await unwrap(api.GET('/api/books/v1/open-liabilities'))).items,
  })

export const useAssets = () =>
  useQuery({
    queryKey: ['assets'],
    queryFn: async () => (await unwrap(api.GET('/api/books/v1/fixed-assets'))).items,
  })

export const useUnregisteredAssets = () =>
  useQuery({
    queryKey: ['unregistered-assets'],
    queryFn: async () => (await unwrap(api.GET('/api/books/v1/fixed-assets/unregistered'))).items,
  })

export const useTreatments = (
  query: Query<'/api/books/v1/fixed-assets/options'>,
  enabled: boolean,
) =>
  useQuery({
    queryKey: ['treatments', query],
    enabled,
    placeholderData: keepPreviousData,
    queryFn: () => unwrap(api.GET('/api/books/v1/fixed-assets/options', { params: { query } })),
  })

/** 登録する前の、償却の予定。 */
export const useAssetSchedule = (body: Schemas['AssetInput'], enabled: boolean) =>
  useQuery({
    queryKey: ['asset-schedule', body],
    enabled,
    queryFn: () => unwrap(api.POST('/api/books/v1/fixed-assets/schedule', { body })),
  })

/** 経費の仕訳を、固定資産の科目に変える。 */
export const toAssetEntry = (entry: Schemas['EntryContent'], account_codes: string[]) =>
  unwrap(api.POST('/api/books/v1/fixed-assets/entry', { body: { entry, account_codes } }))

export const useDepreciation = (year: number) =>
  useQuery({
    queryKey: ['depreciation', year],
    queryFn: () =>
      unwrap(
        api.GET('/api/books/v1/fiscal-years/{year}/depreciation', { params: { path: { year } } }),
      ),
  })

export type AdjustmentKind = 'depreciation' | 'apportionment' | 'consumption-tax'

export const useAdjustment = (year: number, kind: AdjustmentKind) =>
  useQuery({
    queryKey: ['adjustment', year, kind],
    queryFn: () =>
      unwrap(
        api.GET('/api/books/v1/fiscal-years/{year}/adjustments/{kind}', {
          params: { path: { year, kind } },
        }),
      ),
  })

/** その年分に選べる、消費税の特例。 */
export const useTaxOptions = (year: number) =>
  useQuery({
    queryKey: ['tax-options', year],
    enabled: year >= 2025 && year <= 2100,
    queryFn: () => unwrap(api.GET('/api/books/v1/tax-options', { params: { query: { year } } })),
  })

/** 答えから求めた納税義務と、それに合う設定。 */
export const useTaxStatus = (query: Query<'/api/books/v1/tax-status'>) =>
  useQuery({
    queryKey: ['tax-status', query],
    placeholderData: keepPreviousData,
    queryFn: () => unwrap(api.GET('/api/books/v1/tax-status', { params: { query } })),
  })

/** 年分の設定が、税制の条件や、登録済みのものと合うか。 */
export const useSettingsCheck = (year: number) =>
  useQuery({
    queryKey: ['settings-check', year],
    queryFn: () =>
      unwrap(
        api.GET('/api/books/v1/fiscal-years/{year}/settings-check', { params: { path: { year } } }),
      ),
  })

export const useConsumptionTax = (year: number) =>
  useQuery({
    queryKey: ['consumption-tax', year],
    queryFn: () =>
      unwrap(
        api.GET('/api/books/v1/fiscal-years/{year}/consumption-tax', {
          params: { path: { year } },
        }),
      ),
  })

export const useInventoryAdjustments = (year: number) =>
  useQuery({
    queryKey: ['inventory-adjustments', year],
    queryFn: async () =>
      (
        await unwrap(
          api.GET('/api/books/v1/fiscal-years/{year}/inventory-adjustments', {
            params: { path: { year } },
          }),
        )
      ).items,
  })

export const useApportionmentRules = () =>
  useQuery({
    queryKey: ['apportionment-rules'],
    queryFn: async () => (await unwrap(api.GET('/api/books/v1/apportionment-rules'))).items,
  })

type RuleQuery = Query<'/api/books/v1/apportionment-rules/applicable'>

/** 支払いのときに、家事の分を分ける割合。無ければ null。 */
export const useApplicableRule = (query: RuleQuery, enabled: boolean) =>
  useQuery({
    queryKey: ['applicable-rule', query],
    enabled,
    queryFn: async () =>
      (await unwrap(api.GET('/api/books/v1/apportionment-rules/applicable', { params: { query } })))
        .rule,
  })

export const useConfirmations = (year: number) =>
  useQuery({
    queryKey: ['confirmations', year],
    queryFn: async () =>
      (
        await unwrap(
          api.GET('/api/books/v1/fiscal-years/{year}/confirmations', {
            params: { path: { year } },
          }),
        )
      ).items,
  })

export const useDetails = (year: number) =>
  useQuery({
    queryKey: ['details', year],
    queryFn: () =>
      unwrap(
        api.GET('/api/books/v1/fiscal-years/{year}/statement-details', {
          params: { path: { year } },
        }),
      ),
  })

export const useClosingCheck = (year: number, enabled = true) =>
  useQuery({
    queryKey: ['closing-check', year],
    enabled,
    queryFn: () =>
      unwrap(
        api.GET('/api/books/v1/fiscal-years/{year}/closing-check', { params: { path: { year } } }),
      ),
  })

export type Service = 'books' | 'filing'

/** そのサービスの、保存してあるバックアップ。新しい順。 */
export const useBackups = (service: Service) =>
  useQuery({
    queryKey: ['backups', service],
    queryFn: async () =>
      (
        await (service === 'books'
          ? unwrap(api.GET('/api/books/v1/backups'))
          : unwrap(filingApi.GET('/api/filing/v1/backups')))
      ).items,
  })

/** 今月の自動のバックアップ。開いたままの画面でも、失敗に気付けるように読み直す。 */
export const useMonthlyBackup = (service: Service) =>
  useQuery({
    queryKey: ['monthly-backup', service],
    queryFn: () =>
      service === 'books'
        ? unwrap(api.GET('/api/books/v1/backups/monthly'))
        : unwrap(filingApi.GET('/api/filing/v1/backups/monthly')),
    refetchInterval: (query) => (query.state.data?.state === 'DONE' ? 10 : 1) * 60 * 1000,
  })

/** 最後のバックアップに入れられなかった証憑。 */
export const useBrokenDocuments = (service: Service) =>
  useQuery({
    queryKey: ['broken-documents', service],
    queryFn: async () =>
      (
        await (service === 'books'
          ? unwrap(api.GET('/api/books/v1/backups/broken-documents'))
          : unwrap(filingApi.GET('/api/filing/v1/backups/broken-documents')))
      ).items,
    refetchInterval: 10 * 60 * 1000,
  })

export const useSnapshots = (year: number) =>
  useQuery({
    queryKey: ['snapshots', year],
    queryFn: () =>
      unwrap(
        api.GET('/api/books/v1/fiscal-years/{year}/snapshots', { params: { path: { year } } }),
      ),
  })

export const useBalanceConfirmations = (id: string) =>
  useQuery({
    queryKey: ['balance-confirmations', id],
    queryFn: async () =>
      (
        await unwrap(
          api.GET('/api/books/v1/import-sources/{source_id}/balance-confirmations', {
            params: { path: { source_id: id } },
          }),
        )
      ).items,
  })

export const useBalanceSheet = (date: string) =>
  useQuery({
    queryKey: ['balance-sheet', date],
    placeholderData: keepPreviousData,
    queryFn: () =>
      unwrap(api.GET('/api/books/v1/reports/balance-sheet', { params: { query: { date } } })),
  })

export const useIncomeStatement = (query: Query<'/api/books/v1/reports/income-statement'>) =>
  useQuery({
    queryKey: ['income-statement', query],
    placeholderData: keepPreviousData,
    queryFn: () => unwrap(api.GET('/api/books/v1/reports/income-statement', { params: { query } })),
  })

export const useAssetTrend = (query: Query<'/api/books/v1/reports/asset-trend'>) =>
  useQuery({
    queryKey: ['asset-trend', query],
    placeholderData: keepPreviousData,
    queryFn: () => unwrap(api.GET('/api/books/v1/reports/asset-trend', { params: { query } })),
  })

export const useLedger = (query: Query<'/api/books/v1/reports/ledger'>) =>
  useQuery({
    queryKey: ['ledger', query],
    placeholderData: keepPreviousData,
    queryFn: () => unwrap(api.GET('/api/books/v1/reports/ledger', { params: { query } })),
  })

export const useHealth = () =>
  useQuery({
    queryKey: ['health'],
    queryFn: () => unwrap(api.GET('/api/books/v1/health')),
  })

const on = (cursor: string | undefined) => (cursor === undefined ? {} : { cursor })

/** 登録の要求に付けるヘッダ。 */
export interface Key {
  'idempotency-key': string
}

/**
 * 登録や変更の操作。
 *
 * 応答を受け取れなかったときに同じ操作をやり直しても 2 回登録されないように、
 * API が結果を返すまで、同じ内容には同じキーを使う。
 */
export function useCommand<I, O>(
  run: (input: I, key: Key) => Promise<O>,
  /** 一覧を読み直す前にする処理。読み直した一覧から消えるものを、先に画面から外す。 */
  onSaved?: (result: O) => void,
) {
  const client = useQueryClient()
  const pending = useRef<{ content: string; key: string } | null>(null)
  return useMutation<O, unknown, I>({
    mutationFn: async (input) => {
      const content = fingerprint(input)
      if (pending.current?.content !== content) {
        pending.current = { content, key: crypto.randomUUID() }
      }
      try {
        const result = await run(input, { 'idempotency-key': pending.current.key })
        pending.current = null
        return result
      } catch (error) {
        if (error instanceof ApiError && error.body.status < 500) pending.current = null
        throw error
      }
    },
    onSuccess: async (result) => {
      onSaved?.(result)
      // 初めての読み込みの途中だと読み直さないので、保存する前の内容が残る。先に取りやめる
      await client.cancelQueries()
      await client.invalidateQueries()
    },
  })
}

function fingerprint(input: unknown): string {
  return JSON.stringify(input, (_key, value: unknown) =>
    value instanceof File ? [value.name, value.size, value.lastModified] : value,
  )
}

export type { Schemas }
