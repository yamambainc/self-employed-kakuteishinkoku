import { join } from 'node:path'
import { expect, test, type Browser, type Page } from '@playwright/test'

/**
 * 架空の 1 年分を、取込から締めまで通す。
 *
 * 金額は docs/design/screens の見本に合わせる。同じ形の繰り返しの登録だけを、API で済ませる。
 */
const statement = join(import.meta.dirname, '../../testdata/synthetic/gmo_aozora_2026_year.csv')

async function menu(page: Page, name: string) {
  await page
    .getByRole('navigation')
    .getByRole('link', { name: new RegExp(`^${name}`) })
    .click()
  await expect(page.locator('h1')).toContainText(name)
}
const row = (page: Page, text: string | RegExp) => page.getByRole('row').filter({ hasText: text })
const unposted = (page: Page) => page.locator('.state').getByText(/未仕訳/)

async function call<T>(page: Page, path: string, data: unknown): Promise<T> {
  const response = await page.request.post(`/api/books/v1${path}`, {
    data,
    headers: { 'Idempotency-Key': crypto.randomUUID(), 'X-Actor': 'ui' },
  })
  expect(response.ok(), await response.text()).toBe(true)
  return (await response.json()) as T
}

const entry = (
  day: string,
  debit: string,
  credit: string,
  amount: number,
  description: string,
) => ({
  entry_date: day,
  description,
  lines: [
    { side: 'DEBIT', account_code: debit, amount },
    { side: 'CREDIT', account_code: credit, amount },
  ],
})

/** 年末より前に締めても、開いたときの額が、締めた決算と一致する。 */
async function checkClosedFigures(browser: Browser) {
  const context = await browser.newContext()
  const early = await context.newPage()
  await early.clock.setFixedTime('2026-12-28T03:00:00Z')
  await early.goto('/books')
  await expect(early.getByText('12 月 31 日まで。決算の仕訳を含む')).toBeVisible()
  const status = early.locator('.figures')
  await expect(status).toContainText('経費1,650,000')
  await expect(status).toContainText('所得3,150,000')
  await menu(early, '帳票')
  await expect(early.getByLabel('日付')).toHaveValue('2026-12-31')
  await expect(row(early, '所得（青色申告特別控除の前）')).toContainText('3,150,000')
  await early.getByRole('tab', { name: '損益計算書' }).click()
  await expect(early.getByLabel('期間の終わり')).toHaveValue('2026-12-31')
  await expect(row(early, '控除前の所得金額')).toContainText('3,150,000')
  await early.getByRole('tab', { name: '資産推移' }).click()
  await expect(early.getByLabel('決算の仕訳を含める')).toBeChecked()
  await menu(early, '売掛金')
  await expect(early.getByLabel('残高を見る日')).toHaveValue('2026-12-31')
  await context.close()
}

test.describe.configure({ mode: 'serial' })
let page: Page
const problems: string[] = []

test.beforeAll(async ({ browser }) => {
  page = await browser.newPage()
  page.on('pageerror', (e) => problems.push(e.message))
  page.on('console', (m) => {
    if (m.type() === 'error' && !/status of (404|409|422)/.test(m.text())) problems.push(m.text())
  })
})
test.afterAll(async () => {
  await page.close()
})

test('年分、期首残高、取引先、ルールを用意する', async () => {
  await page.goto('/')
  await page.getByLabel('年分').selectOption('2026')
  await page.getByRole('button', { name: '2026 年分を作る' }).click()
  await menu(page, '年分の決算')
  await page.getByRole('tab', { name: '期首残高' }).click()
  await page.getByLabel('1 行目の科目').selectOption({ label: '普通預金' })
  await page.getByLabel('1 行目の残高').fill('1,000,000')
  await page.getByLabel('2 行目の科目').selectOption('accrued_liabilities')
  await page.getByLabel('2 行目の残高').fill('200,000')
  await page.getByRole('button', { name: '期首残高を保存する' }).click()
  await expect(row(page, '元入金')).toContainText('800,000')

  const partners: Record<string, string> = {}
  for (const name of ['架空商会', '架空商事', '架空不動産', '架空工房']) {
    partners[name] = (await call<{ id: string }>(page, '/partners', { name })).id
  }
  const rule = (name: string, pattern: string, account: string, extra = {}) =>
    call(page, '/posting-rules', {
      name,
      counterparty_pattern: pattern,
      account_code: account,
      auto_post: true,
      ...extra,
    })
  await rule('商会の売上', 'カクウシヨウカイ', 'sales', { partner_id: partners['架空商会'] })
  await rule('広告', 'カクウコウコク', 'advertising')
  await rule('カードの引き落とし', 'カクウカード', 'accrued_liabilities')
  await rule('通信費', 'カクウツウシン', 'communication')
  await rule('生活費', 'カクウタロウ', 'owner_draw', { direction: 'OUT' })
  await rule('元手の追加', 'カクウタロウ', 'owner_contribution', { direction: 'IN' })
  await rule('事務所の家賃', 'カクウフドウサン', 'rent', {
    partner_id: partners['架空不動産'],
    tax_category_code: 'purchase_taxable_standard',
  })
  await call(page, '/apportionment-rules', {
    account_code: 'communication',
    business_num: 80,
    business_den: 100,
    timing: 'YEAR_END',
    basis_note: '使う時間',
    valid_from: '2026-01-01',
  })
  // 外注の代金は、後払いにしている
  for (const [day, amount] of [
    ['2026-02-28', 30000],
    ['2026-04-30', 50000],
    ['2026-06-30', 20000],
  ] as const) {
    await call(
      page,
      '/journal-entries',
      entry(day, 'outsourcing', 'accrued_liabilities', amount, '外注の代金'),
    )
  }
  for (const [no, day] of [
    ['A-003', '2026-03-31'],
    ['A-004', '2026-04-30'],
  ] as const) {
    await call(page, '/invoices', {
      partner_id: partners['架空商事'],
      invoice_no: no,
      accrual_date: day,
      total_amount: 110000,
      withholding_amount: 10210,
      sales_lines: [{ amount: 110000 }],
    })
  }
})

/** 源泉徴収された売上の入金。収入は 575,000 円で、20,420 円を引かれている。 */
async function postWithheldSales() {
  const read = async <T>(path: string) =>
    ((await (await page.request.get(`/api/books/v1${path}`)).json()) as { items: T[] }).items
  const partner = (await read<{ id: string; name: string }>('/partners')).find(
    (x) => x.name === '架空商事',
  )
  const items = await read<{ id: string; amount: number; line_date: string }>(
    '/transactions?status=unposted&limit=200',
  )
  const receipts = items.filter((x) => x.amount === 554580)
  expect(receipts).toHaveLength(5)
  for (const x of receipts) {
    await call(page, `/transactions/${x.id}/posting`, {
      entry: {
        entry_date: x.line_date,
        description: '開発の報酬',
        lines: [
          { side: 'DEBIT', account_code: 'ordinary_deposit', amount: 554580 },
          {
            side: 'DEBIT',
            account_code: 'owner_draw_withholding',
            amount: 20420,
            partner_id: partner?.id,
          },
          { side: 'CREDIT', account_code: 'sales', amount: 575000, partner_id: partner?.id },
        ],
      },
    })
  }
}

test('1 年分の明細を取り込み、残りを仕訳する', async () => {
  await menu(page, '取込')
  await page.getByTestId('import-file').setInputFiles(statement)
  await page.getByLabel('名前').fill('事業用口座')
  await page.getByRole('button', { name: '取込元を登録する' }).click()
  await expect(page.getByText('新しい 58 件')).toBeVisible()
  await page.getByRole('button', { name: '取り込む', exact: true }).click()
  await expect(page.getByText('自動の確定 49 件')).toBeVisible()
  await expect(unposted(page)).toContainText('9 件')
  await postWithheldSales()
  await page.reload()
  // 資産の購入 2 件と、請求の入金 2 件が残る
  await expect(unposted(page)).toContainText('4 件')

  await menu(page, '取引の仕訳')
  for (const amount of ['280,000', '150,000']) {
    await row(page, `△ ${amount}`).click()
    await page.getByLabel('借方の科目').selectOption('tools')
    await page.getByLabel('摘要').fill(amount === '280,000' ? '作業用 PC' : '作業机')
    await page.getByRole('button', { name: '確定する' }).click()
    await expect(row(page, `△ ${amount}`)).toHaveCount(0)
  }

  for (const [amount, no] of [
    ['98,790', 'A-003'],
    ['99,790', 'A-004'],
  ] as const) {
    await menu(page, '売掛金')
    await row(page, amount).getByRole('link', { name: '消し込む' }).click()
    await expect(page.getByLabel(`${no} の入金から`)).toHaveValue(amount)
    await page.getByRole('button', { name: '確定する' }).click()
    await expect(page.getByRole('heading', { name: '売掛金', exact: true })).toBeVisible()
  }
  await expect(unposted(page)).toContainText('0 件')
})

test('6 月末の貸借対照表と資産推移が、見本と同じになる', async () => {
  await menu(page, '帳票')
  await page.getByLabel('日付').fill('2026-06-30')
  await expect(page.getByText('貸借 一致')).toBeVisible()
  for (const [name, amount] of [
    ['普通預金', '1,220,000'],
    ['売掛金', '220,000'],
    ['工具器具備品', '430,000'],
    ['事業主貸', '130,000'],
    ['未払金', '100,000'],
    ['元入金', '800,000'],
    ['事業主借', '100,000'],
    ['所得（青色申告特別控除の前）', '1,000,000'],
  ] as const) {
    await expect(row(page, name)).toContainText(amount)
  }
  await expect(row(page, '合計').first()).toContainText('2,000,000')

  await page.getByRole('tab', { name: '資産推移' }).click()
  for (const [month, assets, liabilities] of [
    ['2026-01', '980,000', '60,000'],
    ['2026-02', '1,190,000', '90,000'],
    ['2026-03', '1,420,000', '70,000'],
    ['2026-04', '1,610,000', '120,000'],
    ['2026-05', '1,800,000', '80,000'],
    ['2026-06', '1,870,000', '100,000'],
  ] as const) {
    await expect(row(page, month)).toContainText(assets)
    await expect(row(page, month)).toContainText(liabilities)
  }
})

test('固定資産を登録する', async () => {
  await menu(page, '固定資産')
  await row(page, '作業用 PC').getByRole('button', { name: '登録する' }).click()
  await page.getByRole('radio', { name: /少額減価償却資産の特例/ }).check()
  await expect(page.getByText('今年の残りの限度額 3,000,000 円')).toBeVisible()
  await page.getByRole('button', { name: '登録する' }).click()
  await expect(row(page, '特例で全額')).toContainText('280,000')

  await row(page, '作業机').getByRole('button', { name: '登録する' }).click()
  await page.getByLabel('使用開始日').fill('2026-07-01')
  await page.getByLabel('事業で使う割合').fill('80')
  await expect(page.getByText('今年の残りの限度額 2,720,000 円')).toBeVisible()
  await page.getByRole('radio', { name: /定額法/ }).check()
  await page.getByLabel('耐用年数', { exact: true }).fill('15')
  await page.getByRole('button', { name: '登録する' }).click()
  // 「台帳に登録していない取得」の行が消えるまで待つ
  await expect(row(page, '作業机')).toHaveCount(1)
  await expect(row(page, '作業机')).toContainText('144,975')
})

test('決算の仕訳と、内訳と、確認を済ませる', async () => {
  await menu(page, '年分の決算')
  await page.getByRole('tab', { name: '4 締め' }).click()
  await expect(page.getByRole('button', { name: '決算を締める' })).toBeDisabled()
  await expect(row(page, '減価償却の仕訳')).toContainText('締められない')

  await page.getByRole('tab', { name: '2 決算の仕訳' }).click()
  for (const name of ['2. 減価償却', '3. 家事按分']) {
    const card = page.getByRole('region', { name })
    await card.getByText('計算の根拠').click()
    await expect(
      card.getByText(name === '3. 家事按分' ? '割合の根拠' : /定額法/).first(),
    ).toBeVisible()
    await card.getByRole('button', { name: '登録する' }).click()
    await expect(card).toContainText('登録済み')
  }

  await page.getByRole('tab', { name: '3 内訳' }).click()
  const rent = page.getByRole('region', { name: '地代家賃' })
  await rent.getByRole('button', { name: 'この内容で入力する' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('借りている物件').fill('事務所')
  await dialog.getByRole('button', { name: '保存する' }).click()
  await expect(rent).toContainText('合っています')

  await page.getByRole('tab', { name: '1 設定' }).click()
  const questions = page.getByRole('region', { name: '確認が要ること' })
  await expect(questions).toContainText('決算を締められない確認が、3 つ残っています')
  const answers = [
    [/青色申告の承認/, 'はい'],
    [/消費税の設定/, 'はい'],
    [/帳簿に無い課税売上げ/, 'ない'],
    [/課税事業者だった期間/, 'いいえ'],
  ] as const
  for (const [question, answer] of answers) {
    const choice = page
      .getByRole('radiogroup', { name: question })
      .getByRole('radio', { name: answer, exact: true })
    // 答えは、登録が済んでから画面に出る
    await choice.click()
    await expect(choice).toBeChecked()
  }
  await expect(questions).not.toContainText('未回答')
})

test('証憑の無い経費の扱いを、締める前に決める', async () => {
  await page.getByRole('tab', { name: '4 締め' }).click()
  await expect(row(page, '証憑の無い経費')).toContainText('締められない')
  await expect(page.getByRole('button', { name: '決算を締める' })).toBeDisabled()
  await row(page, '証憑の無い経費').getByRole('link', { name: '確認する' }).click()
  const group = page.getByRole('group', { name: 'まとめて決める' })
  const undecided = row(page, '決まっていない')
  await expect(group).toContainText('選んだ 0 件')
  await expect(group.getByRole('button', { name: '領収書は無い' })).toBeDisabled()
  await expect(undecided.first()).toBeVisible()
  const count = await undecided.count()
  expect(count).toBeGreaterThan(4)

  // 仕訳を訂正せずに、一覧からファイルを付ける
  await undecided.first().getByRole('button', { name: 'ファイルを付ける' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByTestId('picker-file').setInputFiles({
    name: 'receipt.pdf',
    mimeType: 'application/pdf',
    buffer: Buffer.from('%PDF-1.7 fictional'),
  })
  await dialog.getByLabel('種類').selectOption('OTHER')
  await dialog.getByRole('button', { name: '登録して結び付ける' }).click()
  await expect(dialog).toBeHidden()
  await expect(undecided).toHaveCount(count - 1)

  // 2 件に、同じ理由を付ける
  const boxes = page.getByRole('checkbox', { name: /^仕訳 \d+ を選ぶ$/ })
  await boxes.nth(0).check()
  await boxes.nth(1).check()
  await expect(group).toContainText('選んだ 2 件')
  await group.getByRole('button', { name: '領収書は無い' }).click()
  await expect(dialog.getByRole('button', { name: '決める' })).toBeDisabled()
  await dialog.getByLabel('領収書が無い理由（必須）').fill('自動販売機で購入')
  await dialog.getByRole('button', { name: '決める' }).click()
  await expect(dialog).toBeHidden()
  await expect(undecided).toHaveCount(count - 3)

  await page.getByRole('checkbox', { name: 'すべて選ぶ' }).check()
  await group.getByRole('button', { name: '紙で保管している' }).click()
  await expect(page.getByText('仕訳はありません。')).toBeVisible()

  // 決めた内容を詳細で確かめ、変える
  await page.getByLabel('証憑の扱い').selectOption({ label: '領収書は無い' })
  await expect(boxes).toHaveCount(2)
  await page.locator('tr.pick-row').first().getByRole('button').first().click()
  const detail = page.getByRole('region', { name: /^仕訳 \d/ })
  await expect(detail).toContainText('領収書は無い（理由: 自動販売機で購入）')
  await detail.getByRole('button', { name: '決まっていない状態に戻す' }).click()
  await expect(detail.getByText('決まっていない', { exact: true })).toBeVisible()
  await detail.getByRole('button', { name: '紙で保管している' }).click()
  await expect(detail.getByRole('button', { name: '紙で保管している' })).toHaveCount(0)
  await expect(boxes).toHaveCount(1)

  await menu(page, 'ホーム')
  await expect(page.getByRole('heading', { name: '残っている作業' })).toBeVisible()
  await expect(row(page, '証憑の無い経費')).toHaveCount(0)
  await menu(page, '年分の決算')
})

test('決算を締め、解除して直し、締め直す', async ({ browser }) => {
  await page.getByRole('tab', { name: '4 締め' }).click()
  const figures = page.locator('.figures')
  await expect(figures).toContainText('売上4,800,000')
  await expect(figures).toContainText('経費1,650,000')
  await expect(figures).toContainText('控除前の所得3,150,000')
  await expect(row(page, '証憑の無い経費')).toHaveCount(0)
  await page.getByRole('button', { name: '決算を締める' }).click()
  await expect(page.getByText('2026 年分の決算は締めてあります。')).toBeVisible({
    timeout: 30_000,
  })
  await expect(page.locator('.state')).toContainText('締め済み')
  const versions = page.getByRole('region', { name: '締めた決算' })
  await expect(versions.getByRole('row', { name: /現在の版/ })).toContainText('3,150,000')
  await expect(page.getByRole('button', { name: '帳簿を保存する' })).toBeHidden()
  const [file] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('link', { name: '仕訳帳の PDF' }).click(),
  ])
  expect(file.suggestedFilename()).toBe('2026年分_仕訳帳.pdf')

  // 締めの後のバックアップが無いと、開き直しても知らせ、取り直せる
  const NOTICE = '締めた後の、決算のバックアップがありません。'
  await expect(page.getByText(NOTICE)).toHaveCount(0)
  await page.route('**/api/books/v1/backups', (route) =>
    route.request().method() === 'GET' ? route.fulfill({ json: { items: [] } }) : route.fallback(),
  )
  await page.reload()
  await expect(page.getByText(NOTICE)).toBeVisible()
  await page.unroute('**/api/books/v1/backups')
  await page.getByRole('button', { name: '決算のバックアップを取る' }).click()
  await expect(page.getByText(NOTICE)).toHaveCount(0)

  // 次は申告に進むことを、ホームにも示す
  await menu(page, 'ホーム')
  await expect(page.getByRole('link', { name: '申告へ進む' })).toBeVisible()

  await checkClosedFigures(browser)

  // 締めた年分は、直せない
  await menu(page, '仕訳帳')
  await expect(page.getByRole('button', { name: '仕訳を登録' })).toBeDisabled()

  await menu(page, '年分の決算')
  await page.getByRole('tab', { name: '4 締め' }).click()
  await page.getByRole('button', { name: '締めを解除' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('作り直す必要があります')
  await dialog.getByLabel('解除の理由').fill('経費の入力漏れ')
  await dialog.getByRole('button', { name: '解除する' }).click()
  await expect(versions).toContainText('取り下げ')
  await expect(versions).toContainText('経費の入力漏れ')
  const added = await call<{ id: string }>(
    page,
    '/journal-entries',
    entry('2026-12-28', 'supplies', 'owner_contribution', 10000, '文具'),
  )
  await page.reload()
  await expect(figures).toContainText('控除前の所得3,140,000')
  await expect(row(page, '証憑の無い経費')).toContainText('1 件')
  await call(page, '/journal-entries/document-handling', {
    entry_ids: [added.id],
    handling: 'PAPER',
  })
  await page.reload()
  await page.getByRole('button', { name: '決算を締める' }).click()
  await expect(versions.getByRole('row', { name: /現在の版/ })).toContainText('3,140,000', {
    timeout: 30_000,
  })
  await expect(versions.getByRole('row')).toHaveCount(3)
  expect(problems).toEqual([])
})
