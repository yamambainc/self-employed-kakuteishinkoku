import { expect, test, type Page } from '@playwright/test'

/** 税抜経理の課税事業者の年分を、設定から締めと申告書まで通す。空の帳簿から始める。 */

async function menu(page: Page, name: string) {
  await page
    .getByRole('navigation')
    .getByRole('link', { name: new RegExp(`^${name}`) })
    .click()
  await expect(page.locator('h1')).toContainText(name)
}
const row = (page: Page, text: string | RegExp) => page.getByRole('row').filter({ hasText: text })

async function call(page: Page, path: string, data: unknown, service = 'books') {
  const response = await page.request.post(`/api/${service}/v1${path}`, {
    data,
    headers: { 'Idempotency-Key': crypto.randomUUID(), 'X-Actor': 'ui' },
  })
  expect(response.ok(), await response.text()).toBe(true)
}

test.describe.configure({ mode: 'serial' })

test('課税事業者の年分を、精算の仕訳まで済ませて締める', async ({ page }) => {
  await page.goto('/')
  await page.getByLabel('年分').selectOption('2026')
  await page.getByLabel('2024 年の売上').fill('12,000,000')
  await expect(page.getByText('課税事業者です（本則課税）')).toBeVisible()
  await page.getByRole('button', { name: 'すべての項目を自分で選びます' }).click()
  await expect(page.getByRole('radio', { name: '本則課税' })).toBeChecked()
  await expect(page.getByLabel('2 年前の 1 年間')).toHaveValue('12,000,000')
  await page.getByRole('radio', { name: '税抜', exact: true }).check()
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
  await detail.getByRole('button', { name: '紙で保管している' }).click()
  await expect(detail.getByRole('button', { name: '決まっていない状態に戻す' })).toBeVisible()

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
  await expect(page.getByText('2026 年分の決算は締めてあります。')).toBeVisible()
})

test('締めた後に計算が変わると、両方の額と直す順番を示す', async ({ page }) => {
  const note = page.getByText('締めた後に計算が変わったため、消費税の額が違います。')
  const adjustments = '/books/years/2026?tab=adjustments'
  const close = '/books/years/2026?tab=close'
  // 額が同じ間は、何も出さない
  await page.goto(close)
  await expect(page.getByRole('region', { name: '締めた決算' })).toBeVisible()
  await expect(note).toBeHidden()
  await page.goto(adjustments)
  await expect(page.getByRole('table', { name: '消費税の計算' })).toBeVisible()
  await expect(page.getByText('締めた額')).toBeHidden()

  // 計算の変わった版の応答にする
  const change = (path: string, values: object) =>
    page.route(`**/api/books/v1/fiscal-years/2026/${path}`, async (route) => {
      const response = await route.fetch()
      const body = (await response.json()) as object
      await route.fulfill({ response, json: { ...body, ...values } })
    })
  await change('snapshots', {
    consumption_tax_difference: {
      closed_annual_amount: 80000,
      current_annual_amount: 81000,
      items: [],
    },
  })
  await change('adjustments/consumption-tax', { status: 'STALE' })
  await page.reload()
  await expect(page.getByText('締めた額（80,000 円）と違います。')).toBeVisible()
  const tax = page.getByRole('region', { name: '4. 消費税' })
  await expect(tax.getByRole('button', { name: '作り直す' })).toBeDisabled()
  await expect(tax).toContainText('作り直すには、先に締めの解除が要ります。')
  await page.getByRole('link', { name: '「締め」の画面で、直し方を見る' }).click()
  await expect(note).toBeVisible()
  await expect(page.getByText('締めた額 80,000 円、今の計算の額 81,000 円')).toBeVisible()
  const steps = page.getByRole('listitem').filter({ hasText: /締め|仕訳|取り込み/ })
  await expect(steps).toHaveText([
    'この画面で、締めを解除する',
    '消費税の仕訳を作り直す',
    'この画面で、締め直す',
    '申告の画面で、決算を取り込み直す',
  ])

  // 税額が同じで、申告書の欄の値だけが違うとき
  await change('adjustments/consumption-tax', {})
  await change('snapshots', {
    consumption_tax_difference: {
      closed_annual_amount: 80000,
      current_annual_amount: 80000,
      items: [
        { name: '控除対象仕入税額（10%）', closed: 38999, current: 39000 },
        { name: '使った計算式', closed: '原則の計算', current: '第 1 種が 75% 以上の計算' },
      ],
    },
  })
  await page.goto(close)
  await expect(note).toBeHidden()
  await expect(page.getByText('消費税の申告書の欄の値が違います。')).toBeVisible()
  await expect(page.getByText('納める額は変わりません。')).toBeVisible()
  const values = page.getByRole('table', { name: '消費税の値の違い' })
  await expect(values.getByRole('row', { name: /控除対象仕入税額/ })).toContainText('38,99939,000')
  await expect(values.getByRole('row', { name: /使った計算式/ })).toContainText('原則の計算')
  await expect(steps).toHaveText([
    'この画面で、締めを解除する',
    'この画面で、締め直す',
    '申告の画面で、決算を取り込み直す',
  ])
  await page.goto(adjustments)
  await expect(
    page.getByText('税額は締めた額と同じですが、申告書の欄の値が違います。'),
  ).toBeVisible()
})

test('消費税の申告書を、申告の確定を待たずに確定版で開く', async ({ page }) => {
  await page.goto('/')
  await page.getByRole('link', { name: '申告', exact: true }).click()
  await page.getByRole('button', { name: '2026 年分の申告を始める' }).click()
  await page.getByRole('button', { name: 'この決算を取り込む' }).click()
  await expect(page.locator('.state')).toContainText('最新')
  await call(
    page,
    '/filing-years/2026/filing-inputs',
    {
      type: 'TAXPAYER',
      name: '架空 太郎',
      name_kana: 'カクウ タロウ',
      postal_code: '100-0000',
      address: '東京都千代田区架空町1-2-3',
      birth_date: '1990-01-01',
      tax_office: '麹町',
    },
    'filing',
  )
  await page.reload()
  await page.getByRole('tab', { name: /確定/ }).click()
  const documents = page.getByRole('region', { name: '消費税の書類' })
  await expect(documents).not.toContainText('確認用')
  await documents.getByRole('button', { name: '消費税の申告書と付表の転記の一覧' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('row', { name: /^G26 ㉖/ })).toContainText('80,000')
  await expect(dialog).toContainText('付表 2-3')
  await dialog.getByRole('button', { name: '閉じる' }).click()
  const link = documents.getByRole('link', { name: '消費税の申告書と付表の控え' })
  const response = await page.request.get((await link.getAttribute('href')) ?? '')
  expect(response.headers()['content-type']).toBe('application/pdf')

  // 国税庁のスキーマは配布物に無いので、取り込むコマンドを示す
  const etax = page.getByRole('region', { name: '消費税の e-Tax のデータ' })
  await expect(etax).toContainText('python -m filing.schemas install')
})

test('写した設定の印と、設定と合わない仕訳を示す', async ({ page }) => {
  await call(page, '/fiscal-years', { year: 2027 })
  await call(page, '/journal-entries', {
    entry_date: '2027-05-01',
    description: '架空の売上',
    lines: [
      { side: 'DEBIT', account_code: 'cash', amount: 110_000 },
      { side: 'CREDIT', account_code: 'sales', amount: 110_000 },
    ],
  })
  await page.goto('/books/years/2027?tab=settings')
  await expect(page.getByText('前の年分から写した').first()).toBeVisible()
  await page.getByRole('radio', { name: '税込', exact: true }).check()
  await page.getByRole('button', { name: '設定を保存する' }).click()
  await expect(page.getByRole('status')).toContainText('保存しました')
  const problems = page.getByRole('region', { name: '設定の検査' })
  await expect(problems).toContainText('経理方式と合いません')
  await problems.getByRole('link', { name: '合わない仕訳 1 件を見る' }).click()
  await expect(page.getByText('年分の設定と合わない仕訳だけ')).toBeVisible()
  await expect(row(page, '架空の売上')).toHaveCount(1)
})

test('申告情報の削除は、消える内容を確かめてから行う', async ({ page }) => {
  await call(
    page,
    '/filing-years/2026/filing-inputs',
    { type: 'DEDUCTION', kind: 'SOCIAL_INSURANCE', payee_name: '架空年金', amount: 12_000 },
    'filing',
  )
  await page.goto('/filing/years/2026?tab=inputs')
  const saved = row(page, '架空年金')
  await saved.getByRole('button', { name: /削除/ }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('架空年金')
  await expect(dialog).toContainText('12,000 円')
  await dialog.getByRole('button', { name: 'やめる' }).click()
  await expect(saved).toBeVisible()
  await saved.getByRole('button', { name: /削除/ }).click()
  await dialog.getByRole('button', { name: '削除する' }).click()
  await expect(saved).toBeHidden()
})
