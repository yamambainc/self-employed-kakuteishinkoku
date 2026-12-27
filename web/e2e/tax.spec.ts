import { expect, test, type Page } from '@playwright/test'

/** 税抜経理の課税事業者の年分を、設定から締めまで通す。空の帳簿から始める。 */

async function menu(page: Page, name: string) {
  await page
    .getByRole('navigation')
    .getByRole('link', { name: new RegExp(`^${name}`) })
    .click()
  await expect(page.locator('h1')).toContainText(name)
}
const row = (page: Page, text: string | RegExp) => page.getByRole('row').filter({ hasText: text })

async function call(page: Page, path: string, data: unknown) {
  const response = await page.request.post(`/api/books/v1${path}`, {
    data,
    headers: { 'Idempotency-Key': crypto.randomUUID(), 'X-Actor': 'ui' },
  })
  expect(response.ok(), await response.text()).toBe(true)
}

test('課税事業者の年分を、精算の仕訳まで済ませて締める', async ({ page }) => {
  await page.goto('/')
  await page.getByLabel('年分').selectOption('2026')
  await page.getByRole('radio', { name: '本則課税' }).check()
  await page.getByRole('radio', { name: '税抜', exact: true }).check()
  await page.getByLabel('2 年前の 1 年間').fill('12,000,000')
  await page.getByRole('button', { name: '2026 年分を作る' }).click()
  await expect(page.getByRole('heading', { name: 'ホーム' })).toBeVisible()

  const line = (side: string, account_code: string, amount: number, more = {}) => ({
    side,
    account_code,
    amount,
    ...more,
  })
  await call(page, '/journal-entries', {
    entry_date: '2026-05-01',
    description: '架空の売上',
    lines: [line('DEBIT', 'cash', 1_100_000), line('CREDIT', 'sales', 1_100_000)],
  })
  await call(page, '/journal-entries', {
    entry_date: '2026-05-02',
    description: '架空の消耗品',
    lines: [
      line('DEBIT', 'supplies', 110_000, { invoice_status: 'QUALIFIED' }),
      line('CREDIT', 'cash', 110_000),
    ],
  })

  for (const [code, answer] of [
    ['OTHER_TAXABLE_SALES', 'NONE'],
    ['PRIOR_TAXABLE_PERIOD', 'NO'],
    ['BLUE_RETURN_APPROVAL', 'YES'],
    ['CONSUMPTION_TAX_NOTICE', 'YES'],
  ])
    await call(page, '/fiscal-years/2026/confirmations', { code, answer })

  // 訂正では、分けた消費税の行を出さず、税込の額で直す
  await menu(page, '仕訳帳')
  await row(page, '架空の消耗品').click()
  const detail = page.getByRole('region', { name: /^仕訳 \d/ })
  await expect(row(page, '仮払消費税')).toContainText('10,000')
  await detail.getByRole('button', { name: '訂正する' }).click()
  await expect(page.getByLabel('借方の科目')).toHaveCount(1)
  await expect(page.getByLabel('借方の金額')).toHaveValue('110,000')
  await page.getByLabel('借方の金額').fill('220,000')
  await page.getByLabel('貸方の金額').fill('220,000')
  await page.getByLabel('訂正の理由（必須）').fill('金額の誤り')
  await page.getByRole('button', { name: '訂正する' }).click()
  await expect(row(page, '仮払消費税')).toContainText('20,000')

  // 1,000,000 × 7.8% − 200,000 × 7.8% = 62,400、地方消費税 17,600
  await menu(page, '年分の決算')
  await page.getByRole('tab', { name: '決算の仕訳' }).click()
  const result = page.getByRole('table', { name: '消費税の計算' })
  await expect(result.getByRole('row', { name: /納める額/ })).toContainText('80,000')
  await expect(page.getByText('計算の根拠')).toBeVisible()
  const tax = page.getByRole('region', { name: '4. 消費税' })
  await expect(tax).toContainText('まだ登録していません')
  await tax.getByRole('button', { name: '登録する' }).click()
  await expect(tax).toContainText('登録済み')

  await page.getByRole('tab', { name: '4 締め' }).click()
  await page.getByRole('button', { name: '決算を締める' }).click()
  await expect(page.getByText('2026 年分の決算は、締めてあります。')).toBeVisible()
})
