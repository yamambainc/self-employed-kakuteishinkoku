import { expect, test, type Page } from '@playwright/test'

/**
 * 架空の 1 年分の申告を、決算の取込から控えまで通す。closing.spec.ts の後に実行する。
 *
 * 金額は docs/design/screens の見本に合わせる。
 */
const row = (page: Page, text: string | RegExp) => page.getByRole('row').filter({ hasText: text })
const tab = (name: RegExp) => page.getByRole('tab', { name }).click()
const button = (name: string) => page.getByRole('button', { name, exact: true })
const dialog = () => page.getByRole('dialog')

async function books<T>(method: 'GET' | 'POST', path: string, data?: unknown): Promise<T> {
  const response = await page.request.fetch(`/api/books/v1${path}`, {
    method,
    ...(data !== undefined && { data }),
    headers: { 'Idempotency-Key': crypto.randomUUID(), 'X-Actor': 'ui' },
  })
  expect(response.ok(), await response.text()).toBe(true)
  return (await response.json()) as T
}

test.describe.configure({ mode: 'serial' })
let page: Page
const problems: string[] = []

test.beforeAll(async ({ browser }) => {
  page = await browser.newPage()
  page.on('pageerror', (e) => problems.push(e.message))
  page.on('console', (m) => {
    if (m.type() === 'error' && !/status of (400|404|409|422)/.test(m.text()))
      problems.push(m.text())
  })
})
test.afterAll(async () => {
  await page.close()
})

test('申告を始め、締めた決算を取り込む', async () => {
  await page.goto('/')
  await page.getByLabel('年分').selectOption('2026')
  await page.getByRole('link', { name: '申告', exact: true }).click()
  await button('2026 年分の申告を始める').click()
  await expect(page.locator('h1')).toHaveText('2026 年分の申告')
  await expect(page.locator('.state')).toContainText('申告 未確定')
  await expect(row(page, '控除前の所得')).toContainText('3,140,000')
  await button('この決算を取り込む').click()
  await expect(page.locator('.state')).toContainText('確定 版 2')
  await expect(page.locator('.state')).toContainText('最新')
})

test('締め直した決算との違いを見て、取り込み直す', async () => {
  await books('POST', '/fiscal-years/2026/reopen', { reason: '二重の計上' })
  await page.reload()
  await expect(page.getByText('決算の締めが解除されています。')).toBeVisible()

  const { items } = await books<{ items: { id: string; description: string }[] }>(
    'GET',
    '/journal-entries?q=文具&limit=200',
  )
  const wrong = items.find((x) => x.description === '文具')
  await books('POST', `/journal-entries/${wrong?.id ?? ''}/reverse`, { reason: '二重の計上' })
  await books('POST', '/fiscal-years/2026/close', {})
  await page.reload()
  await expect(page.getByText('新しい決算があります。')).toBeVisible()
  await expect(row(page, '経費')).toContainText('1,660,000')
  await expect(row(page, '経費')).toContainText('△ 10,000')
  await expect(row(page, '控除前の所得')).toContainText('3,150,000')
  await expect(row(page, '源泉徴収税額')).toContainText('122,520')
  await button('この決算を取り込む').click()
  await expect(page.locator('.state')).toContainText('確定 版 3')
  await expect(page.getByRole('tab', { name: /1 決算/ })).toContainText('済')
})

test('設定と申告情報を入力する', async () => {
  await tab(/2 設定/)
  await expect(page.getByText('青色 / 免税 / 税込')).toBeVisible()
  await expect(page.getByText('事業所得だけで申告します。')).toBeVisible()
  await button('申告情報へ').click()

  for (const [question, answer] of [
    [/土地建物の譲渡/, 'ない'],
    [/住宅ローン控除/, '受けない'],
  ] as const) {
    const choice = page
      .getByRole('radiogroup', { name: question })
      .getByRole('radio', { name: answer, exact: true })
    await choice.click()
    await expect(choice).toBeChecked()
  }

  await button('申告する人を入力').click()
  await dialog().getByLabel('氏名', { exact: true }).fill('架空 太郎')
  await dialog().getByLabel('氏名（カナ）').fill('カクウ タロウ')
  await dialog().getByLabel('郵便番号').fill('100-0000')
  await dialog().getByLabel('生年月日').fill('1990-01-01')
  await dialog().getByLabel('住所（納税地）').fill('東京都千代田区架空町1-2-3 123456789012')
  await dialog().getByLabel('提出先の税務署').fill('麹町')
  await dialog().getByLabel('還付金の受取口座の金融機関').fill('架空銀行')
  await dialog().getByLabel('預金の種類').selectOption({ label: '普通' })
  await dialog().getByLabel('口座番号').fill('0000000')
  await dialog().getByRole('button', { name: '保存する' }).click()
  // マイナンバーかもしれない番号は、保存しない
  await expect(dialog().getByRole('alert')).toContainText('マイナンバーは保存しない')
  await dialog().getByLabel('住所（納税地）').fill('東京都千代田区架空町1-2-3')
  await dialog().getByRole('button', { name: '保存する' }).click()
  await expect(dialog()).toHaveCount(0)
  await expect(page.getByRole('region', { name: '申告する人' })).toContainText('架空 太郎')

  const deductions = page.getByRole('region', { name: '所得控除' })
  for (const [kind, payee, amount] of [
    ['社会保険料', '架空市 国民健康保険', '206,190'],
    ['社会保険料', '国民年金', '213,810'],
    ['生命保険料（新契約）', '架空生命', '96,000'],
    ['寄附金', '架空町', '3,000'],
  ] as const) {
    await button('控除を足す').click()
    await dialog().getByLabel('控除の種類').selectOption({ label: kind })
    await dialog()
      .getByLabel(/^(支払先|保険料の種類)/)
      .fill(payee)
    await dialog()
      .getByLabel(/支払った額/)
      .fill(amount)
    if (kind === '寄附金')
      await dialog()
        .getByLabel('寄附先の区分')
        .selectOption({ label: '都道府県、市区町村（ふるさと納税）' })
    await dialog().getByRole('button', { name: '保存する' }).click()
    await expect(dialog()).toHaveCount(0)
    await expect(deductions.getByRole('row').filter({ hasText: payee })).toBeVisible()
  }
  // 額は、表の中で直せる
  const donation = page.getByLabel('寄附金（ふるさと納税） 架空町の額')
  await donation.fill('30000')
  await donation.press('Enter')
  await expect(donation).toHaveValue('30,000')

  await deductions
    .getByRole('row')
    .filter({ hasText: '国民年金' })
    .getByRole('button', { name: 'ファイルを付ける' })
    .click()
  await dialog()
    .getByLabel(/ファイル/)
    .setInputFiles({
      name: 'nenkin.pdf',
      mimeType: 'application/pdf',
      buffer: Buffer.from('%PDF-1.7 fictional'),
    })
  await dialog().getByRole('button', { name: '付ける', exact: true }).click()
  await expect(deductions.getByRole('link', { name: 'nenkin.pdf' })).toBeVisible()
})

test('税額と根拠を確かめる', async () => {
  await button('計算の確認へ').click()
  const table = page.getByRole('table', { name: '税額の計算' })
  for (const [name, amount] of [
    ['控除前の所得', '3,150,000'],
    ['青色申告特別控除', '△ 650,000'],
    ['事業所得', '2,500,000'],
    ['所得控除', '△ 1,528,000'],
    ['課税される所得', '972,000'],
    ['所得税', '48,600'],
    ['復興特別所得税', '1,020'],
    ['源泉徴収税額', '△ 122,520'],
  ] as const) {
    await expect(table.getByRole('row', { name: new RegExp(`^${name} ${amount} `) })).toBeVisible()
  }
  await expect(page.locator('.result')).toContainText('還付される税金72,900 円')
  const basis = page.getByRole('complementary', { name: '根拠' })
  await expect(basis).toContainText('期限内に e-Tax で申告する')
  await expect(basis.getByRole('link', { name: /国税庁/ })).toBeVisible()
  // 使った税マスタの値から、税マスタの画面に移る
  await button('所得税の根拠').click()
  await expect(basis).toContainText('5%')
  await basis.getByRole('link', { name: '所得税率' }).click()
  await expect(page.getByRole('heading', { name: '税マスタ' })).toBeVisible()
  await expect(page.getByRole('row', { name: '1,950,000 円未満 5%' })).toBeVisible()
  await page.goBack()
  await button('課税される所得の根拠').click()
  await expect(basis).toContainText('所得 − 所得控除')
})

test('申告を確定し、控えと転記の一覧を開く', async () => {
  await button('確定と書類へ').click()
  await expect(row(page, '控除証明書')).toContainText('3 件')
  await button('申告を確定する').click()
  await expect(button('確定を解除')).toBeVisible({ timeout: 30_000 })
  await expect(page.locator('.state')).toContainText('確定済み')

  await button('確定申告書の転記の一覧').click()
  await expect(dialog()).toContainText('第一表')
  await expect(dialog().getByRole('row', { name: /還付される税金/ })).toContainText('72,900')
  await expect(dialog().getByRole('row', { name: /^G39/ })).toContainText('2,500,000')
  await dialog().getByRole('button', { name: '閉じる' }).click()

  for (const name of ['青色申告決算書の控え', '確定申告書の控え']) {
    const url = await page.getByRole('link', { name }).getAttribute('href')
    const response = await page.request.get(url ?? '')
    expect(response.headers()['content-type']).toBe('application/pdf')
    expect(response.headers()['x-closing-status']).toBe('UP_TO_DATE')
  }

  // 国税庁のスキーマは配布物に無いので、取り込むコマンドを示す
  const etax = page.getByRole('region', { name: 'e-Tax のデータ' })
  await expect(etax).toContainText('python -m filing.schemas install')
  await expect(etax.getByRole('button', { name: '.xtx を作る' })).toBeDisabled()

  // 確定では、申告の分だけを自動で取る
  await expect(page.getByText('バックアップがありません')).toHaveCount(0)
  await button('バックアップ').click()
  await expect(dialog().getByRole('row', { name: /申告/ })).toHaveCount(1)
  await expect(dialog().getByRole('row', { name: /決算と申告/ })).toHaveCount(0)
  await dialog().getByRole('button', { name: '閉じる' }).click()
})

test('確定の後のバックアップが無いと、開き直しても知らせ、取り直せる', async () => {
  const LIST = '**/api/filing/v1/backups'
  await page.route(LIST, (route) =>
    route.request().method() === 'GET' ? route.fulfill({ json: { items: [] } }) : route.fallback(),
  )
  await page.reload()
  await expect(page.getByText('確定した後の、申告のバックアップがありません。')).toBeVisible()
  await expect(page.getByText(/確定は有効です。自動のバックアップに失敗したか/)).toBeVisible()
  await page.unroute(LIST)
  await button('申告のバックアップを取る').click()
  await expect(page.getByText('バックアップがありません')).toHaveCount(0)
})

test('片方のバックアップに失敗しても、結果を別々に示す', async () => {
  const TAKE = '**/api/books/v1/backups'
  await page.route(TAKE, (route) =>
    route.request().method() === 'POST'
      ? route.fulfill({
          status: 409,
          contentType: 'application/problem+json',
          json: {
            type: '/problems/backup-failed',
            title: '証憑のファイルが、保管場所にありません',
            status: 409,
            code: 'backup_failed',
            errors: [],
          },
        })
      : route.fallback(),
  )
  await button('バックアップ').click()
  await dialog().getByRole('button', { name: '今の内容を保存する' }).click()
  await expect(dialog().getByRole('alert')).toContainText('決算の分は、保存できませんでした。')
  await expect(dialog().getByRole('alert')).toContainText('保管場所にありません')
  await expect(dialog().getByRole('status')).toContainText('申告の分を保存しました')
  await page.unroute(TAKE)
  await dialog().getByRole('button', { name: '閉じる' }).click()
})

test('確定の後に決算を締め直すと、作り直しを案内する', async () => {
  await tab(/3 申告情報/)
  await expect(button('控除を足す')).toBeDisabled()
  await books('POST', '/fiscal-years/2026/reopen', { reason: '確かめるため' })
  const added = await books<{ id: string }>('POST', '/journal-entries', {
    entry_date: '2026-12-29',
    lines: [
      { side: 'DEBIT', account_code: 'supplies', amount: 1000 },
      { side: 'CREDIT', account_code: 'owner_contribution', amount: 1000 },
    ],
  })
  await books('POST', '/journal-entries/document-handling', {
    entry_ids: [added.id],
    handling: 'PAPER',
  })
  await books('POST', '/fiscal-years/2026/close', {})
  await page.reload()
  await tab(/5 確定と書類/)
  await expect(page.getByText('確定した後に、決算が変わりました。')).toBeVisible()
  await expect(button('確定申告書の控え')).toBeDisabled()
  await page.getByLabel(/古い決算で作った書類であることを確かめて/).check()
  const url = await page.getByRole('link', { name: '確定申告書の控え' }).getAttribute('href')
  expect((await page.request.get(url ?? '')).status()).toBe(200)

  await button('確定を解除').click()
  await dialog().getByLabel('解除の理由').fill('決算の締め直し')
  await dialog().getByRole('button', { name: '解除する' }).click()
  await expect(page.locator('.state')).toContainText('未確定')
  await tab(/1 決算/)
  await expect(page.getByText('新しい決算があります。')).toBeVisible()
  await button('この決算を取り込む').click()
  await tab(/5 確定と書類/)
  await button('申告を確定する').click()
  await expect(page.locator('.state')).toContainText('確定済み', { timeout: 30_000 })
})

test('その年に初めて損失が出ても、確認に答えて確定できる', async () => {
  await button('確定を解除').click()
  await dialog().getByLabel('解除の理由').fill('株式の損失の入力漏れ')
  await dialog().getByRole('button', { name: '解除する' }).click()
  await expect(page.locator('.state')).toContainText('未確定')

  await tab(/2 設定/)
  const kind = page.getByLabel('上場株式等の譲渡', { exact: true })
  await kind.click()
  await expect(kind).toBeChecked()
  await button('申告情報へ').click()
  await button('所得を足す').click()
  await dialog().getByLabel('支払者', { exact: false }).first().fill('架空証券')
  await dialog()
    .getByLabel(/^収入金額/)
    .fill('500,000')
  await dialog()
    .getByLabel(/^必要経費/)
    .fill('1,000,000')
  await dialog().getByRole('button', { name: '保存する' }).click()
  await expect(dialog()).toHaveCount(0)

  const question = page.getByRole('radiogroup', { name: /特定非常災害/ })
  await expect(question).toBeVisible()
  await expect(page.getByRole('tab', { name: /3 申告情報/ })).not.toContainText('済')
  await question.getByRole('radio', { name: 'ない' }).click()
  await expect(page.getByRole('tab', { name: /3 申告情報/ })).toContainText('済')

  await tab(/5 確定と書類/)
  await expect(page.getByText('株式等に係る譲渡所得等の金額の計算明細書')).toBeVisible()
  await button('申告を確定する').click()
  await expect(page.locator('.state')).toContainText('確定済み', { timeout: 30_000 })
  expect(problems).toEqual([])
})
