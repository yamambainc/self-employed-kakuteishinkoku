import { TaxRules } from '../components/TaxRules'

export function FilingTaxRulesPage({ year }: { year: number }) {
  return (
    <>
      <h1>税マスタ</h1>
      <TaxRules service="filing" year={year} />
    </>
  )
}
