import { join } from 'node:path'
import { expect, test, type Page } from '@playwright/test'

/** 初めて使う人が間違えやすい所。空の帳簿から始める。 */

const STATEMENT = join(import.meta.dirname, '../../testdata/synthetic/gmo_aozora_csv_first_use.csv')
const row = (page: Page, text: string | RegExp) => page.getByRole('row').filter({ hasText: text })

async function menu(page: Page, name: string) {
  await page
    .getByRole('navigation')
    .getByRole('link', { name: new RegExp(`^${name}`) })
    .click()
  await expect(page.locator('h1')).toContainText(name)
}

test.describe.configure({ mode: 'serial' })

let page: Page
test.beforeAll(async ({ browser }) => {
  page = await browser.newPage()
})
test.afterAll(async () => {
  await page.close()
})

test('期首残高を入れて、1 年分の明細を取り込む', async () => {
  await page.goto('/')
  await page.getByLabel('年分').selectOption('2026')
  await page.getByLabel('2024 年の売上').fill('0')
  await page.getByLabel('2025 年の 1〜6 月の売上').fill('0')
  await page.getByRole('button', { name: '2026 年分を作る' }).click()
  await expect(page.getByRole('heading', { name: 'ホーム' })).toBeVisible()
  await menu(page, '年分の決算')
  await page.getByRole('tab', { name: '期首残高' }).click()
  await page.getByRole('combobox', { name: /科目/ }).first().selectOption('ordinary_deposit')
  await page.locator('main input').first().fill('600,000')
  await page.getByRole('button', { name: '期首残高を保存する' }).click()
  await menu(page, '取込')
  await page.getByTestId('import-file').setInputFiles(STATEMENT)
  await page.getByLabel('名前').fill('事業用口座')
  await page.getByRole('button', { name: '取込元を登録する' }).click()
  await page.getByRole('button', { name: '取り込む', exact: true }).click()
  await expect(page.getByText(/新しい明細 8 件/)).toBeVisible()
})

test('手数料と利息は、相手の名前が無くても、科目の候補が出る', async () => {
  await menu(page, '取引の仕訳')
  await page.getByRole('tab', { name: 'まとめて仕訳' }).click()
  for (const [text, account] of [
    ['振込手数料', '支払手数料'],
    ['利息', '事業主借'],
  ] as const) {
    await row(page, text).first().click()
    await expect(page.getByLabel('科目', { exact: true }).locator('option:checked')).toContainText(
      account,
    )
    await page.getByRole('button', { name: '作られる仕訳を確かめる' }).click()
    await page.getByRole('button', { name: /件を確定する/ }).click()
    await expect(page.getByRole('status')).toContainText(`${text}の`)
  }
})

test('源泉徴収された入金から、請求の登録と消込に進む', async () => {
  await page.getByRole('tab', { name: /未仕訳/ }).click()
  await row(page, '299,370').first().click()
  await expect(page.getByText(/入金 299,370 円/)).toBeVisible()
  await page.getByLabel('貸方の科目').selectOption('sales')
  await expect(page.getByText('源泉徴収された後の額かもしれません。')).toBeVisible()
  await page.getByRole('link', { name: '請求を登録する' }).click()
  await expect(page.getByLabel('請求の額')).toHaveValue('330,000')
  await expect(page.getByLabel('源泉徴収の見込み')).toHaveValue('30,630')
  await page.getByRole('button', { name: '取引先を追加' }).click()
  const partner = page.getByRole('dialog', { name: '取引先を追加' })
  // 次の入金から、この取引先と分かるように、明細での名前を残す
  const name = (await partner.getByLabel('明細での名前').inputValue()).trim()
  expect(name).not.toBe('')
  await expect(partner.getByLabel('名前', { exact: true })).toHaveValue(name)
  await expect(partner.getByLabel('既定の科目')).toHaveValue('')
  await partner.getByLabel('名前', { exact: true }).fill('架空商事')
  await partner.getByRole('button', { name: '保存する' }).click()
  await expect(partner).toBeHidden()
  // 請求のフォームは送信されず、入力も残る
  await expect(page.getByLabel('請求の額')).toHaveValue('330,000')
  await expect(page.getByLabel('取引先', { exact: true }).locator('option:checked')).toHaveText(
    '架空商事',
  )
  await page.getByLabel('売上の発生日').fill('2026-01-20')
  await page.getByRole('button', { name: '登録する', exact: true }).click()
  await expect(page.getByRole('heading', { name: '売掛金の消込' })).toBeVisible()
  await expect(page.locator('main')).toContainText('事業主貸（源泉所得税）')
  await page.getByRole('button', { name: '確定する' }).click()
  await expect(page.getByRole('heading', { name: '売掛金', exact: true })).toBeVisible()
})

test('額の大きい買い物を、固定資産として登録する', async () => {
  await menu(page, '取引の仕訳')
  await page.getByRole('tab', { name: 'まとめて仕訳' }).click()
  await row(page, 'カクウデンキ').first().click()
  await page.getByLabel('科目', { exact: true }).selectOption('supplies')
  await page.getByRole('button', { name: '作られる仕訳を確かめる' }).click()
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('1 件は、固定資産かもしれない買い物です')
  // 理由を選んでも、ほかの入力の変更とは扱わない
  await alert.getByRole('radio', { name: /複数の品の合計/ }).check()
  await expect(alert.getByRole('button', { name: 'この理由で経費にする' })).toBeEnabled()
  await alert.getByRole('link', { name: '1 件ずつ仕訳する' }).click()

  await expect(page.getByText(/出金 198,000 円/)).toBeVisible()
  await page.getByLabel('借方の科目').selectOption('supplies')
  await page.getByRole('button', { name: /^確定する/ }).click()
  await page.getByRole('button', { name: '固定資産として登録する' }).click()
  await expect(page.getByLabel('借方の科目').locator('option:checked')).toContainText(
    '工具器具備品',
  )
  await page.getByRole('button', { name: /^確定する/ }).click()
  await expect(page.getByRole('heading', { name: '資産を登録' })).toBeVisible()
  await expect(page.getByRole('textbox', { name: '取得価額' })).toHaveValue('198,000')
  await page.getByRole('radio', { name: /一括償却資産/ }).check()
  await page.getByRole('button', { name: /登録する/ }).click()
  await expect(row(page, '一括償却資産')).toContainText('198,000')
})

test('家で使っていたものを選んだ後でも、種類を開業費に変えて登録する', async () => {
  await menu(page, '固定資産')
  await page.getByRole('button', { name: '資産を登録' }).click()
  await page.getByLabel('名前', { exact: true }).fill('架空の開業費')
  await page.getByLabel('取得日').fill('2026-01-05')
  await page.getByRole('textbox', { name: '取得価額' }).fill('50,000')
  const converted = page.getByRole('checkbox', { name: /家で使っていたもの/ })
  await converted.check()
  await page.getByLabel('種類').selectOption('DEFERRED')
  await expect(converted).toHaveCount(0)
  await page.getByRole('radio', { name: /任意償却/ }).check()
  await page.getByRole('button', { name: '登録する' }).click()
  await expect(page.getByRole('region', { name: '架空の開業費' })).toBeVisible()
})

test('年末の明細の無い期間を、1 回で済ませる', async () => {
  await menu(page, '年分の決算')
  await page.getByRole('tab', { name: '4 締め' }).click()
  // 年の始めの 1 月 1 日から 4 日は、期首残高とつながるので出ない
  const gaps = row(page, '明細の無い期間')
  await expect(gaps).toContainText('2026-12-20 〜 2026-12-31')
  await expect(gaps).not.toContainText('2026-01-01')
  await gaps.getByRole('button', { name: /取引は無かった（残高 612,792 円のまま）/ }).click()
  await expect(gaps).toHaveCount(0)
})

test('2 年目の年分を開いていても、帳簿の開始より前から使う資産を登録し、変更する', async () => {
  const response = await page.request.post('/api/books/v1/fiscal-years', {
    data: { year: 2027 },
    headers: { 'Idempotency-Key': crypto.randomUUID(), 'X-Actor': 'ui' },
  })
  expect(response.ok(), await response.text()).toBe(true)
  await page.reload()
  await page.getByLabel('年分').selectOption('2027')
  await menu(page, '固定資産')
  await page.getByRole('button', { name: '資産を登録' }).click()
  await page.getByLabel('名前', { exact: true }).fill('架空の測定器')
  await page.getByLabel('取得日').fill('2025-01-10')
  await expect(page.getByLabel('使用開始日')).toHaveValue('2025-01-10')
  await page.getByRole('textbox', { name: '取得価額' }).fill('400,000')
  await page.getByRole('radio', { name: /定額法/ }).check()
  await page.getByLabel('耐用年数', { exact: true }).fill('4')
  // 開いている 2027 年ではなく、最初の年分の期首の残高を入れる
  const opening = page.getByLabel('2026 年の期首の未償却残高')
  await opening.fill('300,000')
  await expect(row(page, /^2026/)).toContainText('200,000')
  await page.getByRole('button', { name: '登録する' }).click()
  const detail = page.getByRole('region', { name: '架空の測定器' })
  await expect(detail).toContainText('2026 年の期首から引き継ぎ（未償却残高 300,000 円）')

  await detail.getByRole('button', { name: '変更する' }).click()
  await expect(opening).toHaveValue('300,000')
  await opening.fill('280,000')
  await page.getByRole('button', { name: '変更する' }).click()
  await expect(detail).toContainText('2026 年の期首から引き継ぎ（未償却残高 280,000 円）')

  // 使用開始日を最初の年分に直すと、前に入れた期首の残高は残らない
  await detail.getByRole('button', { name: '変更する' }).click()
  await page.getByLabel('使用開始日').fill('2026-02-01')
  await expect(opening).toHaveCount(0)
  const saved = page.waitForRequest((r) => r.method() === 'PUT')
  await page.getByRole('button', { name: '変更する' }).click()
  expect((await saved).postDataJSON()).toMatchObject({
    service_started_on: '2026-02-01',
    opening_year: null,
    opening_book_amount: null,
    opening_revised_cost_amount: null,
  })
  await expect(detail).toBeVisible()
  await expect(detail).not.toContainText('期首から引き継ぎ')
})

test('2 年目の年分を開いていても、帳簿の開始日より前の請求を登録し、変更する', async () => {
  await expect(page.getByLabel('年分')).toHaveValue('2027')
  await menu(page, '売掛金')
  await page.getByRole('button', { name: '請求を登録' }).click()
  await page.getByLabel('取引先', { exact: true }).selectOption({ label: '架空商事' })
  const amount = page.getByLabel('請求の額')
  const day = page.getByLabel('売上の発生日')
  const notice = page.getByText('帳簿の開始日より前の請求です。')
  await day.fill('2026-12-20')
  await amount.fill('100,000')
  await page.getByRole('button', { name: '行を足す' }).click()
  await amount.nth(1).fill('20,000')

  // 売上の行は出さず、全部の行の合計を 1 つの額として示す
  await day.fill('2025-12-20')
  await expect(notice).toBeVisible()
  await expect(page.getByLabel('売上の科目')).toHaveCount(0)
  await expect(amount).toHaveValue('120,000')
  await amount.fill('110,000')

  // 発生日を戻すと、元の行と額に戻る
  await day.fill('2026-12-20')
  await expect(amount).toHaveCount(2)
  await expect(amount.first()).toHaveValue('100,000')
  await expect(amount.nth(1)).toHaveValue('20,000')
  await expect(page.getByText('合計 120,000 円')).toBeVisible()

  // 行を変えた後は、前に直した額ではなく、新しい合計を示す
  await amount.nth(1).fill('30,000')
  await day.fill('2025-12-20')
  await expect(amount).toHaveValue('130,000')
  await amount.fill('125,000')
  const sent = page.waitForRequest((r) => r.method() === 'POST' && r.url().endsWith('/invoices'))
  await page.getByRole('button', { name: '登録する', exact: true }).click()
  expect((await sent).postDataJSON()).toMatchObject({ total_amount: 125_000, sales_lines: [] })
  const detail = page.getByRole('region', { name: '架空商事の請求' })
  await expect(detail).toContainText('125,000 円')
  await expect(detail).toContainText('帳簿の開始日より前の請求なので、ありません')

  await detail.getByRole('button', { name: '変更する' }).click()
  await expect(notice).toBeVisible()
  await amount.fill('90,000')
  await page.getByRole('button', { name: '変更する' }).click()
  await expect(detail).toContainText('90,000 円')
  await expect(detail).toContainText('帳簿の開始日より前の請求なので、ありません')
})
