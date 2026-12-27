import { useQuery } from '@tanstack/react-query'

import { filingApi, unwrap, type FilingSchemas } from './client'

const PATH = '/api/filing/v1/filing-years/{year}'
const at = (year: number) => ({ params: { path: { year } } })

export const useFilingYears = () =>
  useQuery({
    queryKey: ['filing', 'years'],
    queryFn: async () => (await unwrap(filingApi.GET('/api/filing/v1/filing-years'))).items,
  })

export const useClosingStatus = (year: number, enabled = true) =>
  useQuery({
    queryKey: ['filing', 'closing-status', year],
    enabled,
    // 決算の画面で締め直した後に戻ったら、読み直す
    staleTime: 0,
    queryFn: () => unwrap(filingApi.GET(`${PATH}/closing-status`, at(year))),
  })

/** 取り込んだときの内容を、取り込まずに求める。 */
export const useImportPreview = (year: number, snapshotId: string | null) =>
  useQuery({
    queryKey: ['filing', 'import-preview', year, snapshotId],
    enabled: snapshotId !== null,
    queryFn: () =>
      unwrap(
        filingApi.POST(`${PATH}/closing-imports`, {
          params: {
            path: { year },
            header: { 'idempotency-key': crypto.randomUUID() },
            query: { dry_run: true },
          },
          body: { kind: 'FINAL', snapshot_id: snapshotId },
        }),
      ),
  })

export const useFilingConfirmations = (year: number) =>
  useQuery({
    queryKey: ['filing', 'confirmations', year],
    queryFn: async () => (await unwrap(filingApi.GET(`${PATH}/confirmations`, at(year)))).items,
  })

export const useFilingInputs = (year: number) =>
  useQuery({
    queryKey: ['filing', 'inputs', year],
    queryFn: () => unwrap(filingApi.GET(`${PATH}/filing-inputs`, at(year))),
  })

export const useLosses = () =>
  useQuery({
    queryKey: ['filing', 'losses'],
    queryFn: async () => (await unwrap(filingApi.GET('/api/filing/v1/loss-carryovers'))).items,
  })

export const useCalculation = (year: number) =>
  useQuery({
    queryKey: ['filing', 'calculation', year],
    queryFn: () => unwrap(filingApi.GET(`${PATH}/calculation`, at(year))),
  })

export const useFinalizationCheck = (year: number, enabled: boolean) =>
  useQuery({
    queryKey: ['filing', 'finalization-check', year],
    enabled,
    queryFn: () => unwrap(filingApi.GET(`${PATH}/finalization-check`, at(year))),
  })

export const useReports = (year: number) =>
  useQuery({
    queryKey: ['filing', 'reports', year],
    queryFn: () => unwrap(filingApi.GET(`${PATH}/reports`, at(year))),
  })

export type Report = FilingSchemas['SavedReport']['report']
export type ClosingState = FilingSchemas['ClosingStatus']['status']

export const useTranscription = (year: number, report: Report, acknowledged: ClosingState | null) =>
  useQuery({
    queryKey: ['filing', 'transcription', year, report, acknowledged],
    queryFn: () =>
      unwrap(
        filingApi.GET(`${PATH}/transcription/{report}`, {
          params: {
            path: { year, report },
            query: acknowledged ? { acknowledged_closing_status: acknowledged } : {},
          },
        }),
      ),
  })

/** e-Tax のデータの、出力の前の検査。 */
export type EtaxKind = 'income-tax' | 'consumption-tax'

export const useEtaxCheck = (year: number, kind: EtaxKind) =>
  useQuery({
    queryKey: ['filing', 'etax-check', year, kind],
    queryFn: async () => {
      const found = await unwrap(
        filingApi.GET(`${PATH}/etax-data/{kind}`, {
          params: { path: { year, kind }, query: { dry_run: true } },
        }),
      )
      if (typeof found === 'string') throw new Error('検査の結果を読めません')
      return found
    },
  })
