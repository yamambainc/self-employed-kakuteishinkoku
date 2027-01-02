import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, test, type Locator, type Page } from '@playwright/test'

/** 架空の明細。中身は scripts/make-synthetic.py にある。 */
const statement = (name: string) => join(import.meta.dirname, '../../testdata/synthetic', name)

const PDF = Buffer.from(
  `%PDF-1.4
1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj
2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj
3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 100]/Contents 4 0 R/Resources<</Font<</F 5 0 R>>>>>>endobj
4 0 obj<</Length 42>>stream
BT /F 18 Tf 20 40 Td (5,500 YEN) Tj ET
endstream endobj
5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj
trailer<</Root 1 0 R>>
`,
)

/** 日本語の文字が入った PDF。フォントを埋め込まず、文字コードの表が要る形にする。 */
function textPdf(...lines: string[]) {
  const hex = (text: string) => Buffer.from(text, 'utf16le').swap16().toString('hex')
  const stream = lines
    .map((t, i) => `BT /F 12 Tf 40 ${700 - i * 30} Td <${hex(t)}> Tj ET`)
    .join('\n')
  return Buffer.from(`%PDF-1.4
1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj
2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj
3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 800]/Contents 4 0 R/Resources<</Font<</F 5 0 R>>>>>>endobj
4 0 obj<</Length ${stream.length}>>stream
${stream}
endstream endobj
5 0 obj<</Type/Font/Subtype/Type0/BaseFont/HeiseiMin-W3/Encoding/UniJIS-UTF16-H/DescendantFonts[6 0 R]>>endobj
6 0 obj<</Type/Font/Subtype/CIDFontType0/BaseFont/HeiseiMin-W3/CIDSystemInfo<</Registry(Adobe)/Ordering(Japan1)/Supplement 4>>/FontDescriptor 7 0 R>>endobj
7 0 obj<</Type/FontDescriptor/FontName/HeiseiMin-W3/Flags 4/FontBBox[0 -200 1000 900]/ItalicAngle 0/Ascent 800/Descent -200/CapHeight 700/StemV 80>>endobj
trailer<</Root 1 0 R>>
`)
}

/** 画面を移り、移り終わるまで待つ。 */
async function menu(page: Page, name: string) {
  await page
    .getByRole('navigation')
    .getByRole('link', { name: new RegExp(`^${name}`) })
    .click()
  await expect(page.getByRole('heading', { level: 1, name })).toBeVisible()
}
const row = (page: Page, text: string | RegExp) => page.getByRole('row').filter({ hasText: text })
/** 一覧の行を選び、右の内容が切り替わるまで待つ。 */
async function pick(page: Page, text: string) {
  await row(page, text).click()
  await expect(row(page, text)).toHaveAttribute('aria-current', 'true')
}
/** 入力の途中で取引先を登録する。重なったダイアログは、上の 1 枚だけが閉じる。 */
async function addPartner(within: Page | Locator, name: string) {
  const opener = within.getByRole('button', { name: '取引先を追加' }).first()
  const dialog = page.getByRole('dialog', { name: '取引先を追加' })
  const others = page.getByRole('dialog')
  const below = await others.count()
  const close = [
    () => page.keyboard.press('Escape'),
    () => dialog.getByRole('button', { name: 'やめる' }).click(),
  ]
  for (const act of close) {
    await opener.click()
    await expect(dialog.getByLabel('既定の科目')).toHaveValue('')
    await dialog.getByLabel('名前', { exact: true }).fill('やめる名前')
    await act()
    await expect(dialog).toBeHidden()
    await expect(others).toHaveCount(below)
    await expect(opener).toBeFocused()
  }
  await opener.click()
  await expect(dialog.getByLabel('名前', { exact: true })).toHaveValue('')
  await dialog.getByLabel('名前', { exact: true }).fill(name)
  await dialog.getByRole('button', { name: '保存する' }).click()
  await expect(dialog).toBeHidden()
  await expect(others).toHaveCount(below)
  await expect(opener).toBeFocused()
}
const unposted = (page: Page) => page.locator('.state').getByText(/未仕訳/)

test.describe.configure({ mode: 'serial' })

let page: Page
const problems: string[] = []

test.beforeAll(async ({ browser }) => {
  page = await browser.newPage()
  page.on('pageerror', (e) => problems.push(e.message))
  page.on('console', (m) => {
    // 422 と 409 は、画面が理由を示すための応答
    if (m.type() === 'error' && !/status of (409|422)/.test(m.text())) problems.push(m.text())
  })
})

test.afterAll(async () => {
  await page.close()
})

test('最初の年分と期首残高を作る', async () => {
  await page.goto('/')
  await expect(page.getByRole('heading', { name: '最初の年分を作る' })).toBeVisible()
  await page.getByLabel('年分').selectOption('2026')
  // 登録の有無と過去の売上から、免税か課税かと、特例を示す
  const answer = page.getByRole('region', { name: '消費税の質問' })
  const registered = answer.getByRole('radiogroup', { name: /インボイス/ })
  await expect(answer.getByRole('status')).toContainText('過去の売上を入れると')
  // 登録だけを答えても、特例を使えるかは売上で決まることを示す
  await registered.getByLabel('はい').check()
  await expect(answer.getByRole('status')).toContainText(
    '2024 年の売上と、2025 年の 1〜6 月の売上を入れると、2 割特例を使えるか',
  )
  await registered.getByLabel('いいえ').check()
  await answer.getByLabel('2024 年の売上').fill('0')
  await answer.getByLabel('2025 年の 1〜6 月の売上').fill('0')
  await expect(answer.getByRole('status')).toContainText('免税事業者です')
  await registered.getByLabel('はい').check()
  await expect(answer.getByRole('status')).toContainText('課税事業者です（本則課税）')
  await expect(answer.getByLabel('2 割特例を使う')).toBeChecked()
  await registered.getByLabel('いいえ').check()
  await expect(answer.getByRole('status')).toContainText('免税事業者です')
  await page.getByRole('button', { name: '2026 年分を作る' }).click()
  await expect(page.getByRole('heading', { name: 'ホーム' })).toBeVisible()
  await expect(row(page, '期首残高')).toContainText('まだ入力していません')

  await menu(page, '年分の決算')
  await page.getByRole('tab', { name: '期首残高' }).click()
  await page.getByLabel('1 行目の科目').selectOption({ label: '普通預金' })
  await page.getByLabel('1 行目の残高').fill('1,000,000')
  await page.getByLabel('2 行目の科目').selectOption('accrued_liabilities')
  await page.getByLabel('2 行目の残高').fill('200000')
  await expect(row(page, '元入金')).toContainText('800,000')
  await page.getByRole('button', { name: '期首残高を保存する' }).click()
  await expect(page.getByText('期首残高を保存しました。')).toBeVisible()
  await expect(page.getByLabel('2 行目の残高')).toHaveValue('200,000')
})

test('明細を取り込む', async () => {
  await menu(page, '取込')
  await page.getByTestId('import-file').setInputFiles(statement('gmo_aozora_2026-04.csv'))
  await expect(page.getByText('この口座は、まだ登録されていません。')).toBeVisible()
  await page.getByLabel('名前').fill('事業用口座')
  await page.getByRole('button', { name: '取込元を登録する' }).click()
  await expect(page.getByText('新しい 7 件')).toBeVisible()
  await expect(page.getByText('残高 一致')).toBeVisible()
  await expect(unposted(page)).toContainText('0 件')
  await page.getByRole('button', { name: '取り込む', exact: true }).click()
  await expect(page.getByText('取り込みました。')).toBeVisible()
  await expect(unposted(page)).toContainText('7 件')

  const [download] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('link', { name: '元のファイル' }).click(),
  ])
  const saved = readFileSync(await download.path())
  expect(saved.equals(readFileSync(statement('gmo_aozora_2026-04.csv')))).toBe(true)
})

test('明細の元のファイルと行を示し、請求の候補が無い入金からも消込に進む', async () => {
  await menu(page, '取引の仕訳')
  await row(page, /(?<!△ )98,790/)
    .first()
    .click()
  await expect(page.getByText(/入金 98,790 円/)).toBeVisible()
  await expect(page.locator('main')).toContainText(/\.csv の \d+ 行目/)
  await page.getByRole('link', { name: '売掛金の消込' }).click()
  await expect(page.getByRole('heading', { name: '売掛金の消込' })).toBeVisible()
})

test('証憑を登録し、候補から仕訳する', async () => {
  await menu(page, '証憑')
  await page
    .getByTestId('document-files')
    .setInputFiles({ name: 'receipt.pdf', mimeType: 'application/pdf', buffer: PDF })
  const dialog = page.getByRole('dialog', { name: '証憑を登録' })
  await dialog.getByRole('button', { name: '登録する' }).click()
  await expect(dialog.getByText('取引日を入力してください')).toBeVisible()
  await dialog.getByLabel('取引日').fill('2026-04-09')
  await dialog.getByLabel('金額').fill('5500')
  await addPartner(dialog, '架空通信')
  await expect(dialog.getByLabel('取引日')).toHaveValue('2026-04-09')
  await expect(dialog.getByLabel('金額')).toHaveValue('5500')
  await expect(dialog.getByLabel('取引先').locator('option:checked')).toHaveText('架空通信')
  await dialog.getByRole('button', { name: '登録する' }).click()
  await expect(dialog).toBeHidden()
  await expect(row(page, '架空通信')).toContainText('なし')

  await menu(page, '取引の仕訳')
  await expect(page.getByText('2026-04-10　出金 5,500 円')).toBeVisible()
  await page.getByRole('radio', { name: /架空通信の証憑/ }).check()
  await expect(page.getByRole('link', { name: 'receipt.pdf' })).toBeVisible()
  await page.getByLabel('借方の科目').selectOption('supplies')
  await page.getByLabel('摘要').fill('4 月分 通信料')
  // 確定は、キーボードだけでもできる
  await page.getByLabel('摘要').press('Enter')
  await expect(unposted(page)).toContainText('6 件')
  // 次の未仕訳の取引に移る
  await expect(page.getByText('2026-04-10　出金 3,300 円')).toBeVisible()
  // 候補が無いので、科目から入力を続けられる
  await expect(page.getByLabel('借方の科目')).toBeFocused()
})

test('検索や期間の欄の Enter では、確定しない', async () => {
  await menu(page, '取引の仕訳')
  await pick(page, '12,000')
  await page.getByLabel('借方の科目').selectOption('supplies')
  await expect(page.getByRole('button', { name: '確定する' })).toBeEnabled()
  const posted: string[] = []
  page.on('request', (q) => {
    if (q.method() === 'POST') posted.push(q.url())
  })
  await page.getByLabel('検索').press('Enter')
  await page.getByLabel('期間の始まり').press('Enter')
  await page.waitForTimeout(300)
  expect(posted).toEqual([])
  await expect(unposted(page)).toContainText('6 件')
})

test('仕訳帳で訂正する', async () => {
  await menu(page, '仕訳帳')
  await row(page, '4 月分 通信料').click()
  // 読み直した後でも、口座の行は固定する
  await page.reload()
  const detail = page.getByRole('region', { name: '仕訳 2' })
  await expect(detail).toContainText('消耗品費')
  await expect(detail).toContainText('事業用口座')
  await detail.getByRole('button', { name: '訂正する' }).click()

  await expect(page.getByLabel('貸方の金額')).toBeDisabled()
  await page.getByLabel('借方の科目').selectOption('communication')
  await page.getByLabel('訂正の理由').fill('科目の誤り')
  await page.getByRole('button', { name: '訂正する' }).click()
  const corrected = page.getByRole('region', { name: '仕訳 4' })
  await expect(corrected).toContainText('通信費')
  await expect(corrected).toContainText('訂正前 仕訳 2')
  await expect(corrected).toContainText('科目の誤り')
  await expect(corrected.getByRole('link', { name: 'receipt.pdf' })).toBeVisible()

  // 開始仕訳と訂正後の仕訳だけが見える
  await expect(page.locator('tbody tr.pick-row')).toHaveCount(2)
  await page.getByLabel('訂正前の仕訳と反対仕訳を隠す').uncheck()
  await expect(page.locator('tbody tr.pick-row')).toHaveCount(4)
  await expect(unposted(page)).toContainText('6 件')
})

test('取引を選ぶと、前の取引の入力欄がその場で消える', async () => {
  await menu(page, '取引の仕訳')
  await pick(page, '12,000')
  await page.getByLabel('借方の科目').selectOption('supplies')
  await expect(page.getByRole('button', { name: '確定する' })).toBeEnabled()
  const after = await row(page, '60,000').evaluate(async (element: HTMLElement) => {
    element.click()
    // 次の操作を受け付ける前に、切り替わっていること
    await Promise.resolve()
    const confirm = [...document.querySelectorAll('button')].find((b) =>
      b.textContent.startsWith('確定する'),
    )
    return { title: document.querySelector('.r .big')?.textContent, disabled: confirm?.disabled }
  })
  expect(after).toEqual({ title: '2026-04-25　出金 60,000 円', disabled: true })
})

test('住宅の家賃は、税区分を選んでから、家事の分と分けて仕訳する', async () => {
  await menu(page, '取引の仕訳')
  await pick(page, '60,000')
  await page.getByLabel('借方の科目').selectOption('rent')
  await page.getByRole('button', { name: '確定する' }).click()
  await expect(page.getByText('税区分を選んでください').last()).toBeVisible()
  await page.getByLabel('借方の税区分').selectOption({ label: '非課税仕入' })
  await page.getByLabel('借方の金額').fill('24,000')
  await expect(page.getByRole('button', { name: '確定する' })).toBeDisabled()
  await page.getByRole('button', { name: '行を分ける' }).first().click()
  await expect(page.getByLabel('借方の金額').nth(1)).toHaveValue('36,000')
  await page.getByLabel('借方の科目').nth(1).selectOption('owner_draw')
  await page.getByRole('button', { name: '確定する' }).click()
  await expect(unposted(page)).toContainText('5 件')
})

test('ルールを作り、期間の重なる明細を取り込む', async () => {
  await menu(page, '取引の仕訳')
  await pick(page, '8,640')
  await page.getByLabel('借方の科目').selectOption('utilities')
  await page.getByRole('button', { name: 'ルールにする' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('取り込んだときに、自動で確定する').check()
  await dialog.getByRole('button', { name: 'ルールを作る' }).click()
  await expect(dialog).toBeHidden()

  await menu(page, '取込')
  await page.getByTestId('import-file').setInputFiles(statement('gmo_aozora_2026-04_05.csv'))
  await expect(page.getByText('新しい 4 件')).toBeVisible()
  await expect(page.getByText('取込済み 7 件')).toBeVisible()
  await page.getByRole('button', { name: '取り込む', exact: true }).click()
  await expect(page.getByText('自動の確定 1 件')).toBeVisible()
  // 5 件に、自動で確定した 1 件を除く 3 件が加わる
  await expect(unposted(page)).toContainText('8 件')

  await page.getByTestId('import-file').setInputFiles(statement('gmo_aozora_2026-04.csv'))
  await expect(page.getByText('同じ内容のファイルを取り込み済みです')).toBeVisible()
  await expect(page.getByRole('button', { name: '取り込む', exact: true })).toBeHidden()
})

test('同じ動きを表す仕訳を、2 回計上しない', async () => {
  await menu(page, '仕訳帳')
  await page.getByRole('button', { name: '仕訳を登録' }).click()
  await page.getByLabel('取引日').fill('2026-05-06')
  await page.getByLabel('借方の科目').selectOption('supplies')
  await page.getByLabel('借方の金額').fill('4320')
  await page.getByLabel('貸方の科目').selectOption({ label: '普通預金' })
  await expect(page.getByRole('button', { name: '登録する' })).toBeDisabled()
  await page.getByLabel('貸方の金額').fill('4320')
  await page.getByRole('button', { name: '登録する' }).click()
  await expect(page.getByRole('region', { name: /仕訳 \d+/ })).toContainText('消耗品費')

  await menu(page, '取引の仕訳')
  await pick(page, '4,320')
  await expect(page.getByText('すでに登録されている可能性があります')).toBeVisible()
  await expect(page.getByRole('button', { name: '確定する' })).toBeDisabled()
  await page.getByRole('radio', { name: /登録済みの仕訳/ }).check()
  await page.getByRole('button', { name: 'この仕訳に対応させる' }).click()
  await expect(unposted(page)).toContainText('7 件')
  // 一覧の先頭ではなく、隣の取引に移る
  await expect(page.locator('tbody tr.pick-row').first()).toHaveAttribute('aria-current', 'false')
})

test('口座間の移動をまとめ、1 つの仕訳にする', async () => {
  await menu(page, '取込')
  await page.getByTestId('import-file').setInputFiles(statement('gmo_aozora_savings_2026-04.csv'))
  await page.getByLabel('名前').fill('積立口座')
  await page.getByLabel('この口座の科目').selectOption({ label: '定期預金' })
  await page.getByRole('button', { name: '取込元を登録する' }).click()
  await page.getByRole('button', { name: '取り込む', exact: true }).click()
  await expect(unposted(page)).toContainText('8 件')

  await menu(page, '取引の仕訳')
  await pick(page, '△ 12,000')
  const combine = async () => {
    await page.getByRole('radio', { name: /口座間の移動/ }).check()
    await page.getByRole('button', { name: '口座間の移動としてまとめる' }).click()
    await expect(page.getByLabel('借方の科目')).toHaveValue('time_deposit')
    await expect(page.getByLabel('貸方の科目')).toHaveValue('ordinary_deposit')
    await expect(unposted(page)).toContainText('7 件')
  }
  await combine()
  // 取り消すと、相手の科目を選ぶ形に戻る
  await page.getByRole('button', { name: 'まとめを取り消す' }).click()
  await expect(page.getByLabel('借方の科目')).toHaveValue('')
  await expect(page.getByRole('button', { name: '確定する' })).toBeDisabled()
  await expect(unposted(page)).toContainText('8 件')
  await combine()
  await page.getByRole('button', { name: '確定する' }).click()
  await expect(unposted(page)).toContainText('6 件')
})

test('帳票の金額から、もとの仕訳をたどる', async () => {
  await menu(page, '帳票')
  await page.getByLabel('日付').fill('2026-05-31')
  await expect(page.getByText('貸借 一致')).toBeVisible()
  // 期首 1,000,000 から、仕訳した 5,500、60,000、9,720、4,320、12,000 を引く
  await row(page, '普通預金').getByRole('link').click()
  await expect(page.getByRole('tab', { name: '総勘定元帳' })).toHaveAttribute(
    'aria-selected',
    'true',
  )
  await expect(row(page, '期首残高')).toContainText('1,000,000')
  await expect(row(page, '合計')).toContainText('908,460')
  await expect(row(page, '仕訳 2 の反対仕訳')).toBeVisible()
  await expect(row(page, '4 月分 通信料').last()).toContainText('通信費')

  await page.getByRole('tab', { name: '損益計算書' }).click()
  await page.getByLabel('期間の終わり').fill('2026-05-31')
  await expect(row(page, '経費の計')).toContainText('43,540')
  await expect(row(page, '青色申告特別控除前の所得金額')).toContainText('△ 43,540')

  await row(page, '通信費').getByRole('link').click()
  await expect(row(page, '合計')).toContainText('5,500')

  await page.getByRole('tab', { name: '資産推移' }).click()
  await page.getByLabel('期間の終わり').fill('2026-05')
  await expect(page.getByRole('img', { name: '資産、純資産、負債の推移' })).toBeVisible()
  await expect(row(page, '2026-05')).toContainText('920,460')

  await page.getByRole('tab', { name: '総勘定元帳' }).click()
  const [pdf] = await Promise.all([
    page.waitForEvent('download'),
    page.getByRole('link', { name: '総勘定元帳の PDF' }).click(),
  ])
  expect(pdf.suggestedFilename()).toBe('2026年分_総勘定元帳_確認用.pdf')
  expect(
    readFileSync(await pdf.path())
      .subarray(0, 5)
      .toString(),
  ).toBe('%PDF-')
})

test('入金を、源泉徴収と手数料を含めて請求に割り当てる', async () => {
  await menu(page, '売掛金')
  await page.getByRole('button', { name: '請求を登録' }).click()
  await page.getByLabel('取引先').selectOption({ label: '架空通信' })
  await page.getByLabel('請求書の番号').fill('A-003')
  await page.getByLabel('売上の発生日').fill('2026-03-31')
  await page.getByLabel('請求の額').fill('110,000')
  await page.getByLabel('源泉徴収の見込み').fill('10,210')
  await page.getByRole('button', { name: '登録する' }).click()
  await expect(row(page, 'A-003')).toContainText('110,000')
  // 翌月の請求に写すと、番号のほかが入る
  await page.getByRole('button', { name: '翌月の請求に写す' }).click()
  await expect(page.getByLabel('売上の発生日')).toHaveValue('2026-04-30')
  await expect(page.getByLabel('請求の額')).toHaveValue('110,000')
  await expect(page.getByLabel('請求書の番号')).toHaveValue('')
  await page.getByRole('button', { name: 'やめる' }).click()

  await row(page, '98,790').getByRole('link', { name: '消し込む' }).click()
  await expect(page.getByLabel('A-003 の入金から')).toHaveValue('98,790')
  await expect(page.getByLabel('A-003 の源泉徴収')).toHaveValue('10,210')
  await expect(page.getByLabel('A-003 の手数料')).toHaveValue('1,000')
  await expect(page.getByText('一致', { exact: true })).toBeVisible()
  await expect(row(page, '事業主貸（源泉所得税）')).toContainText('10,210')
  // 請求を選び直すと、入金の額までと、源泉徴収の見込みが入る
  await page.getByLabel('A-003 に割り当てる').uncheck()
  await expect(page.getByLabel('A-003 の入金から')).toHaveValue('')
  await page.getByLabel('A-003 に割り当てる').click()
  await expect(page.getByLabel('A-003 の入金から')).toHaveValue('98,790')
  await expect(page.getByLabel('A-003 の源泉徴収')).toHaveValue('10,210')
  await expect(page.getByLabel('A-003 の手数料')).toHaveValue('')
  // 残高を超える割り当てと、合わない差額では、確定できない
  await page.getByLabel('A-003 の手数料').fill('1,001')
  await expect(page.getByRole('button', { name: '確定する' })).toBeDisabled()
  await page.getByLabel('A-003 の手数料').fill('1,000')
  await page.getByRole('button', { name: '確定する' }).click()
  await expect(page.getByText('消し込みました。')).toBeVisible()
  await expect(page.getByRole('heading', { name: '売掛金', exact: true })).toBeVisible()
  await expect(unposted(page)).toContainText('5 件')
  await expect(page.getByText('請求はありません。')).toBeVisible()

  await page.getByRole('tab', { name: '源泉徴収' }).click()
  await expect(row(page, '架空通信')).toContainText('10,210')

  // 消込の仕訳は、売掛金の画面で直す
  await menu(page, '仕訳帳')
  await row(page, '架空通信 売掛金の入金').click()
  await page.getByRole('link', { name: '売掛金の画面で、消込を取り消して直す' }).click()
  await expect(row(page, 'A-003')).toBeVisible()
})

test('計上済みの未払金の支払いを、2 回計上しない', async () => {
  await menu(page, '仕訳帳')
  await page.getByRole('button', { name: '仕訳を登録' }).click()
  await page.getByLabel('取引日').fill('2026-03-31')
  await page.getByLabel('借方の科目').selectOption('communication')
  await page.getByLabel('借方の金額').fill('3300')
  await page.getByLabel('貸方の科目').selectOption('accrued_liabilities')
  await page.getByLabel('貸方の金額').fill('3300')
  await page.getByLabel('摘要').fill('3 月分 回線')
  await page.getByRole('button', { name: '登録する' }).click()
  await expect(page.getByRole('region', { name: /仕訳 \d+/ })).toContainText('3 月分 回線')

  await menu(page, '取引の仕訳')
  await row(page, '3,300').first().click()
  await page.getByLabel('借方の科目').selectOption('communication')
  await expect(page.getByText('経費にすると、2 回計上されます')).toBeVisible()
  await expect(page.getByRole('button', { name: '確定する' })).toBeDisabled()
  await page.getByRole('radio', { name: /未払金の支払い/ }).check()
  await expect(page.getByRole('heading', { name: /計上したときの仕訳/ })).toBeVisible()
  await page.getByRole('button', { name: '確定する' }).click()
  await expect(unposted(page)).toContainText('4 件')
})

test('固定資産を登録し、減価償却と家事按分の仕訳を作る', async () => {
  await menu(page, '仕訳帳')
  await page.getByRole('button', { name: '仕訳を登録' }).click()
  await page.getByLabel('取引日').fill('2026-06-20')
  await page.getByLabel('借方の科目').selectOption('tools')
  await page.getByLabel('借方の金額').fill('150000')
  await page.getByLabel('貸方の科目').selectOption('owner_contribution')
  await page.getByLabel('貸方の金額').fill('150000')
  await page.getByLabel('摘要').fill('作業机')
  await page.getByRole('button', { name: '登録する' }).click()
  await expect(page.getByRole('region', { name: /仕訳 \d+/ })).toContainText('作業机')

  await menu(page, '固定資産')
  await row(page, '作業机').getByRole('button', { name: '登録する' }).click()
  await page.getByLabel('使用開始日').fill('2026-07-01')
  await page.getByLabel('事業で使う割合').fill('80%')
  // 10 万円以上なので、使い始めた年の経費にはできない
  await expect(page.getByRole('radio', { name: /使い始めた年の経費/ })).toBeDisabled()
  await page.getByRole('radio', { name: /定額法/ }).check()
  await page.getByLabel('耐用年数', { exact: true }).fill('15')
  await page.getByLabel('耐用年数の根拠').fill('事務机（主に金属製）')
  await expect(row(page, '2026（6 か月）')).toContainText('5,025')
  await expect(row(page, '2026（6 か月）')).toContainText('4,020')
  await page.getByRole('button', { name: '登録する' }).click()
  // 「台帳に登録していない取得」の行が消えるまで待つ
  await expect(row(page, '作業机')).toHaveCount(1)
  await expect(row(page, '作業机')).toContainText('144,975')

  await menu(page, 'マスタ')
  await page.getByRole('tab', { name: '按分の割合' }).click()
  await page.getByRole('button', { name: '割合を追加' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('按分する科目').selectOption('communication')
  await dialog.getByLabel('事業で使う割合').fill('80%')
  await dialog.getByLabel('割合の根拠').fill('使う時間')
  await dialog.getByLabel('始まりの日').fill('2026-01-01')
  await dialog.getByRole('button', { name: '保存する' }).click()
  await expect(dialog).toBeHidden()

  await menu(page, '年分の決算')
  await page.getByRole('tab', { name: '決算の仕訳' }).click()
  const depreciation = page.getByRole('region', { name: '2. 減価償却' })
  await expect(depreciation).toContainText('まだ登録していません')
  await depreciation.getByRole('button', { name: '登録する' }).click()
  await expect(depreciation).toContainText('登録済み')
  const apportionment = page.getByRole('region', { name: '3. 家事按分' })
  // 通信費 8,800 円の 20%
  await expect(row(page, '事業主貸').last()).toContainText('1,760')
  await apportionment.getByRole('button', { name: '登録する' }).click()
  await expect(apportionment).toContainText('登録済み')
})

test('支払いのときに、家事の分を分ける', async () => {
  await menu(page, 'マスタ')
  await page.getByRole('tab', { name: '按分の割合' }).click()
  await page.getByRole('button', { name: '割合を追加' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('按分する科目').selectOption('utilities')
  await dialog.getByLabel('事業で使う割合').fill('80%')
  await dialog.getByLabel('分けるとき').selectOption('ENTRY')
  await dialog.getByLabel('割合の根拠').fill('使う時間')
  await dialog.getByLabel('始まりの日').fill('2026-01-01')
  await dialog.getByRole('button', { name: '保存する' }).click()
  await expect(dialog).toBeHidden()

  await menu(page, '仕訳帳')
  await page.getByRole('button', { name: '仕訳を登録' }).click()
  await page.getByLabel('取引日').fill('2026-06-20')
  await page.getByLabel('借方の科目').selectOption('utilities')
  await page.getByLabel('借方の金額').fill('5501')
  // 経費を減らす貸方の行では、分けない
  await page.getByLabel('貸方の科目').selectOption('utilities')
  await expect(page.getByRole('button', { name: /^家事の分を分ける/ })).toHaveCount(1)
  await page.getByRole('button', { name: '家事の分を分ける（事業 80%）' }).click()
  await expect(page.getByLabel('借方の金額').nth(0)).toHaveValue('4,400')
  await expect(page.getByLabel('借方の金額').nth(1)).toHaveValue('1,101')
  await expect(page.getByLabel('借方の科目').nth(1)).toHaveValue('owner_draw')
  await page.getByRole('button', { name: 'やめる' }).click()
})

test('口座番号の無い形式とカードの利用明細から、店名を補う', async () => {
  const before = await unposted(page).textContent()
  await menu(page, '取込')
  // 期間の違う、同じ明細の無いファイルでは、取込元を選んでおかない
  const other = readFileSync(statement('gmo_aozora_csv_2026-04_05.csv')).toString('latin1')
  await page.getByTestId('import-file').setInputFiles({
    name: 'other.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from(other.replaceAll('"20260', '"20250'), 'latin1'),
  })
  await expect(page.getByText('同じ明細を取り込んだ取込元はありません。')).toBeVisible()
  await expect(page.getByRole('radio', { name: /事業用口座/ })).not.toBeChecked()
  await expect(page.getByRole('button', { name: 'この取込元で確かめる' })).toBeDisabled()
  await page.getByRole('button', { name: 'やめる' }).click()

  await page.getByTestId('import-file').setInputFiles(statement('gmo_aozora_csv_2026-04_05.csv'))
  await expect(page.getByText('どの口座の明細ですか。')).toBeVisible()
  // 同じ明細を取り込んでいる口座を、先に選んである
  await expect(page.getByRole('radio', { name: /事業用口座/ })).toBeChecked()
  await page.getByRole('button', { name: 'この取込元で確かめる' }).click()
  await expect(page.getByText('新しい 0 件')).toBeVisible()
  await expect(page.getByText('仕訳は変わりません')).toBeVisible()
  await page.getByRole('button', { name: '取り込む', exact: true }).click()
  await expect(page.getByText(/に、店名や摘要を補いました/)).toBeVisible()

  await page.getByTestId('import-file').setInputFiles(statement('gmo_aozora_debit_2026-04_05.csv'))
  await expect(page.getByText('この利用明細の取込元を登録します。')).toBeVisible()
  await page.getByLabel('名前').fill('デビットカード')
  await page.getByLabel('実際にお金が動く口座').selectOption({ label: '事業用口座' })
  await page.getByRole('button', { name: '取込元を登録する' }).click()
  await expect(page.getByText('承認番号と金額が合う利用明細 4 件')).toBeVisible()
  await page.getByRole('button', { name: '取り込む', exact: true }).click()
  await expect(page.getByText(/承認番号で銀行の取引に自動で結び付けました/)).toBeVisible()
  await expect(unposted(page)).toHaveText(before ?? '')

  await menu(page, '取引の仕訳')
  await expect(page.getByRole('tab', { name: '未結付の利用明細 0' })).toBeVisible()
  await pick(page, '3,300')
  await expect(page.getByText('自動で結び付け')).toBeVisible()
  await expect(row(page, '3,300').first()).toContainText('KAKU')

  // 取り消した結び付けを、候補から選び直す
  await page.getByRole('button', { name: '結び付けを取り消す' }).click()
  await page.getByRole('tab', { name: '未結付の利用明細 1' }).click()
  await pick(page, '3,300')
  await expect(page.locator('label.pick').first()).toContainText('承認番号が同じ')
  await expect(page.locator('label.pick').first()).toContainText('金額の差 0 円')
  await page.locator('label.pick').first().click()
  await page.getByRole('button', { name: '結び付ける', exact: true }).click()
  await expect(page.getByRole('tab', { name: '未結付の利用明細 0' })).toBeVisible()
})

test('同じ店の未仕訳を、まとめて私的な支出にする', async () => {
  await menu(page, '取引の仕訳')
  await page.getByRole('tab', { name: 'まとめて仕訳' }).click()
  await row(page, 'KAKU *BOOKS').first().click()
  const targets = page.getByRole('table', { name: 'まとめる取引' })
  await expect(targets).toContainText('3,300')
  await page.getByRole('button', { name: '私的な支出' }).click()
  await page.getByRole('button', { name: '作られる仕訳を確かめる' }).click()
  const totals = page.getByRole('table', { name: '作られる仕訳の合計' })
  await expect(totals.getByRole('row', { name: /事業主貸/ })).toContainText('3,300')

  // 入力を変えたら、確かめ直すまで確定できない
  await page.getByLabel('摘要（空なら相手の名前）').fill('私用の本')
  await expect(totals).toBeHidden()
  await page.getByRole('button', { name: '作られる仕訳を確かめる' }).click()
  await page.getByRole('button', { name: '1 件を確定する' }).click()
  await expect(page.getByRole('status')).toContainText('1 件を仕訳しました')
  await menu(page, '仕訳帳')
  await expect(row(page, '私用の本')).toContainText('事業主貸')
})

test('取引の仕訳の途中で、取引先を登録する', async () => {
  await menu(page, '取引の仕訳')
  await pick(page, '60,000')
  const before = (await unposted(page).textContent()) ?? ''
  const history = page.getByRole('radio', { name: /過去の仕訳/ })
  await history.check()
  await expect(page.getByLabel('借方の科目')).toHaveValue('rent')
  await page.getByLabel('摘要').fill('事務所')
  await expect(page.getByRole('button', { name: '確定する' })).toBeEnabled()
  const opener = page.getByRole('button', { name: '取引先を追加' })
  const dialog = page.getByRole('dialog', { name: '取引先を追加' })
  const kept = async () => {
    await expect(dialog).toBeHidden()
    await expect(opener).toBeFocused()
    await expect(page.getByLabel('借方の科目')).toHaveValue('rent')
    await expect(page.getByLabel('摘要')).toHaveValue('事務所')
  }

  await opener.press('Enter')
  await expect(dialog.getByLabel('名前', { exact: true })).toHaveValue('カクウフドウサン(ユ')
  await expect(dialog.getByLabel('明細での名前')).toHaveValue('カクウフドウサン(ユ')
  await expect(dialog.getByLabel('既定の科目')).toHaveValue('rent')
  // 入力欄の外の Enter でも、後ろの仕訳は確定しない
  const posted: string[] = []
  page.on('request', (q) => {
    if (q.method() === 'POST') posted.push(q.url())
  })
  await dialog.getByRole('heading').click()
  await page.keyboard.press('Enter')
  await page.evaluate(() => {
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
  })
  await page.keyboard.press('Enter')
  await page.waitForTimeout(300)
  expect(posted).toEqual([])
  await expect(dialog).toBeVisible()
  await expect(unposted(page)).toHaveText(before)
  await page.keyboard.press('Escape')
  await kept()
  await expect(page.getByLabel('借方の取引先')).toHaveValue('')

  await opener.press('Enter')
  await dialog.getByLabel('名前', { exact: true }).fill('架空不動産')
  await dialog.getByLabel('名前', { exact: true }).press('Enter')
  await kept()
  const partner = page.getByLabel('借方の取引先')
  await expect(partner.locator('option:checked')).toHaveText('架空不動産')
  await expect(unposted(page)).toHaveText(before)
  // 候補も新しくなり、選んであった候補はそのまま残る
  await expect(history).toBeChecked()
  await expect(page.getByRole('radio', { name: /「架空不動産」の既定の科目/ })).toBeVisible()

  // 手で選んだときも、空の科目にだけ入る
  await partner.selectOption('')
  await page.getByLabel('借方の科目').selectOption('supplies')
  await partner.selectOption({ label: '架空不動産' })
  await expect(page.getByLabel('借方の科目')).toHaveValue('supplies')
  await partner.selectOption('')
  await page.getByLabel('借方の科目').selectOption('')
  await partner.selectOption({ label: '架空不動産' })
  await expect(page.getByLabel('借方の科目')).toHaveValue('rent')
})

test('まとめて仕訳の途中で、取引先を登録する', async () => {
  await menu(page, '取引の仕訳')
  await page.getByRole('tab', { name: 'まとめて仕訳' }).click()
  await page.getByRole('button', { name: 'カ)カクウシヨウジ' }).click()
  const account = page.getByLabel('科目', { exact: true })
  await account.selectOption('sales')
  await page.getByRole('button', { name: '作られる仕訳を確かめる' }).click()
  const checked = page.getByRole('table', { name: '作られる仕訳の合計' })
  await expect(checked).toBeVisible()

  // ダイアログの中の入力では、確かめた結果を消さない
  await page.getByRole('button', { name: '取引先を追加' }).click()
  const dialog = page.getByRole('dialog', { name: '取引先を追加' })
  const name = dialog.getByLabel('名前', { exact: true })
  await expect(name).toHaveValue('カ)カクウシヨウジ')
  await expect(dialog.getByLabel('既定の科目')).toHaveValue('sales')
  await name.fill('架空商事')
  await dialog.getByRole('button', { name: 'やめる' }).click()
  await expect(checked).toBeVisible()

  // 登録した取引先を選ぶと、確かめ直す。空の科目には、既定の科目が入る
  await page.getByRole('button', { name: '取引先を追加' }).click()
  await name.fill('架空商事')
  await dialog.getByRole('button', { name: '保存する' }).click()
  await expect(dialog).toBeHidden()
  await expect(checked).toBeHidden()
  const partner = page.getByLabel('取引先', { exact: true })
  await expect(partner.locator('option:checked')).toHaveText('架空商事')
  await partner.selectOption('')
  await account.selectOption('')
  await partner.selectOption({ label: '架空商事' })
  await expect(account).toHaveValue('sales')
})

test('仕訳帳の登録の途中で取引先を登録し、マスタで変更する', async () => {
  await menu(page, '仕訳帳')
  await page.getByRole('button', { name: '仕訳を登録' }).click()
  await page.getByLabel('取引日').fill('2026-06-21')
  await page.getByLabel('借方の金額').fill('700')
  await page.getByRole('button', { name: '取引先を追加' }).first().click()
  const dialog = page.getByRole('dialog', { name: '取引先を追加' })
  const name = dialog.getByLabel('名前', { exact: true })
  await expect(name).toHaveValue('')
  await expect(dialog.getByLabel('明細での名前')).toHaveValue('')
  await name.fill('架空書店')
  await dialog.getByLabel('明細での名前').fill('カクウフドウサン(ユ')
  await dialog.getByLabel('既定の科目').selectOption('books')
  await dialog.getByRole('button', { name: '保存する' }).click()
  // 誤りはダイアログの中に出し、入力を残す
  await expect(dialog.getByRole('alert')).toContainText('登録')
  await expect(name).toHaveValue('架空書店')
  await dialog.getByLabel('明細での名前').fill('')
  await dialog.getByRole('button', { name: '保存する' }).click()
  await expect(dialog).toBeHidden()

  // 後ろのフォームは送信されず、入力も残る
  await expect(page.getByRole('heading', { name: '仕訳を登録' })).toBeVisible()
  await expect(page.getByLabel('取引日')).toHaveValue('2026-06-21')
  await expect(page.getByLabel('借方の金額')).toHaveValue('700')
  await expect(page.getByLabel('借方の科目')).toHaveValue('books')
  await expect(page.getByLabel('借方の取引先').locator('option:checked')).toHaveText('架空書店')
  // 貸方には、経費の科目を入れない
  await page.getByLabel('貸方の取引先').selectOption({ label: '架空書店' })
  await expect(page.getByLabel('貸方の科目')).toHaveValue('')
  await page.getByRole('button', { name: 'やめる' }).click()

  await menu(page, 'マスタ')
  await page.getByRole('tab', { name: '取引先' }).click()
  await expect(row(page, '架空書店')).toContainText('新聞図書費')
  await row(page, '架空書店').getByRole('button', { name: '変更' }).click()
  const change = page.getByRole('dialog', { name: '取引先を変更' })
  await expect(change.getByLabel('名前', { exact: true })).toHaveValue('架空書店')
  await change.getByLabel('既定の科目').selectOption('supplies')
  await change.getByRole('button', { name: '保存する' }).click()
  await expect(change).toBeHidden()
  await expect(row(page, '架空書店')).toContainText('消耗品費')
  await page.getByRole('button', { name: '取引先を追加' }).click()
  await name.fill('架空運送')
  await dialog.getByRole('button', { name: '保存する' }).click()
  await expect(row(page, '架空運送')).toBeVisible()
})

test('取引先の保存の途中では閉じず、失敗したら閉じられる', async () => {
  // 証憑のダイアログの上に重ねる
  await menu(page, '証憑')
  await page
    .getByTestId('document-files')
    .setInputFiles({ name: 'stamp.pdf', mimeType: 'application/pdf', buffer: PDF })
  const below = page.getByRole('dialog', { name: '証憑を登録' })
  await below.getByLabel('金額').fill('840')
  await below.getByRole('button', { name: '取引先を追加' }).click()
  const dialog = page.getByRole('dialog', { name: '取引先を追加' })
  const cancel = dialog.getByRole('button', { name: 'やめる' })
  let answer = () => {}
  await page.route('**/api/books/v1/partners', async (route) => {
    if (route.request().method() !== 'POST') return route.fallback()
    await new Promise<void>((resolve) => (answer = resolve))
    await route.fallback()
  })
  const press = async () => {
    await expect(cancel).toBeDisabled()
    // ブラウザは、続けて押した Esc の cancel を止めさせない
    for (let i = 0; i < 6; i++) await page.keyboard.press('Escape', { delay: 50 })
    // 入力の位置が無くても、押し続けても、閉じない
    await page.evaluate(() => {
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
    })
    for (let i = 0; i < 6; i++) await page.keyboard.down('Escape')
    await page.keyboard.up('Escape')
    await expect(dialog).toBeVisible()
    await expect(below).toBeVisible()
    answer()
  }
  await dialog.getByLabel('名前', { exact: true }).fill('架空通信')
  await dialog.getByRole('button', { name: '保存する' }).click()
  await press()
  // 同じ名前があるので失敗する
  await expect(dialog.getByRole('alert')).toBeVisible()
  await expect(cancel).toBeEnabled()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()

  await below.getByRole('button', { name: '取引先を追加' }).click()
  await dialog.getByLabel('名前', { exact: true }).fill('架空郵便')
  await dialog.getByRole('button', { name: '保存する' }).click()
  await press()
  await expect(dialog).toBeHidden()
  await expect(below.getByLabel('取引先').locator('option:checked')).toHaveText('架空郵便')
  await expect(below.getByLabel('金額')).toHaveValue('840')
  await page.unroute('**/api/books/v1/partners')
  await page.keyboard.press('Escape')
  await expect(below).toBeHidden()
})

test('請求、内訳、仕訳に付ける証憑の途中でも、同じダイアログで取引先を登録する', async () => {
  await menu(page, '売掛金')
  await page.getByRole('button', { name: '請求を登録' }).click()
  await page.getByLabel('請求書の番号').fill('B-001')
  await addPartner(page, '架空広告')
  await expect(page.getByLabel('取引先').locator('option:checked')).toHaveText('架空広告')
  await expect(page.getByLabel('請求書の番号')).toHaveValue('B-001')
  await page.getByRole('button', { name: 'やめる' }).click()

  await menu(page, '年分の決算')
  await page.getByRole('tab', { name: '3 内訳' }).click()
  const rent = page.getByRole('region', { name: '地代家賃' })
  await rent
    .getByRole('button', { name: /追加|入力する/ })
    .last()
    .click()
  const detail = page.getByRole('dialog', { name: '地代家賃の内訳' })
  await detail.getByLabel('借りている物件').fill('倉庫')
  await addPartner(detail, '架空倉庫')
  await expect(detail.getByLabel('支払先').locator('option:checked')).toHaveText('架空倉庫')
  await expect(detail.getByLabel('借りている物件')).toHaveValue('倉庫')
  await page.keyboard.press('Escape')
  await expect(detail).toBeHidden()

  await menu(page, '仕訳帳')
  await page.getByRole('button', { name: '仕訳を登録' }).click()
  await page.getByLabel('摘要', { exact: true }).fill('チラシ')
  await page.getByRole('button', { name: '証憑を追加' }).click()
  await page
    .getByTestId('picker-file')
    .setInputFiles({ name: 'flyer.pdf', mimeType: 'application/pdf', buffer: PDF })
  const picker = page.getByRole('dialog', { name: '証憑を追加' })
  await picker.getByLabel('金額').fill('700')
  await addPartner(picker, '架空印刷')
  await expect(picker.getByLabel('取引先').locator('option:checked')).toHaveText('架空印刷')
  await expect(picker.getByLabel('金額')).toHaveValue('700')
  await page.keyboard.press('Escape')
  await expect(picker).toBeHidden()
  await expect(page.getByLabel('摘要', { exact: true })).toHaveValue('チラシ')
  await page.getByRole('button', { name: 'やめる' }).click()
})

test('仕訳帳で選んだ仕訳を、まとめて取り消す', async () => {
  await menu(page, '仕訳帳')
  const group = page.getByRole('group', { name: 'まとめて決める' })
  const box = (text: string) => row(page, text).getByRole('checkbox')
  const reverse = page.getByRole('button', { name: 'まとめて取り消す' })
  const count = async () => Number.parseInt(/\d+/.exec(await unposted(page).innerText())?.[0] ?? '')
  const before = await count()
  await expect(reverse).toBeDisabled()

  // 絞り込みで見えなくなった仕訳は、対象にしない
  await box('私用の本').check()
  await box('架空通信 売掛金の入金').check()
  await expect(group).toContainText('選んだ 2 件')
  await page.getByLabel('摘要の検索').fill('私用')
  await expect(group).toContainText('選んだ 1 件')
  await page.getByLabel('摘要の検索').fill('')
  await expect(group).toContainText('選んだ 2 件')

  // 取り消せない仕訳を外すと、残りを取り消せる
  await reverse.click()
  const dialog = page.getByRole('dialog')
  const obstacles = dialog.getByRole('table', { name: '取り消せない仕訳' })
  await expect(obstacles.getByRole('row', { name: /架空通信 売掛金の入金/ })).toContainText(
    '消込から作った仕訳です',
  )
  await dialog.getByLabel('取り消しの理由（必須）').fill('二重の計上')
  await expect(dialog.getByRole('button', { name: '2 件を取り消す' })).toBeDisabled()
  await dialog.getByRole('button', { name: '1 件を選択から外す' }).click()
  await expect(obstacles).toBeHidden()
  await expect(dialog).toContainText('もとの取引 1 件は、未仕訳に戻ります。')
  await dialog.getByRole('button', { name: '1 件を取り消す' }).click()
  await expect(dialog).toBeHidden()
  await expect(row(page, '私用の本')).toHaveCount(0)
  await expect(row(page, '架空通信 売掛金の入金')).toBeVisible()
  await expect(group).toContainText('選んだ 0 件')
  await expect.poll(count).toBe(before + 1)
})

test('確かめた後にほかの画面で取り消された仕訳を、外して進める', async () => {
  const post = async (path: string, data: unknown) => {
    const response = await page.request.post(`/api/books/v1/journal-entries${path}`, {
      data,
      headers: { 'Idempotency-Key': crypto.randomUUID(), 'X-Actor': 'ui' },
    })
    expect(response.ok(), await response.text()).toBe(true)
    return (await response.json()) as { id: string }
  }
  const names = ['私用 1', '私用 2', '私用 3', '私用 4']
  const ids: string[] = []
  for (const description of names) {
    const lines = [
      { side: 'DEBIT', account_code: 'owner_draw', amount: 100 },
      { side: 'CREDIT', account_code: 'owner_contribution', amount: 100 },
    ]
    ids.push((await post('', { entry_date: '2026-06-01', description, lines })).id)
  }
  const reverseElsewhere = (no: number) => post(`/${ids[no] ?? ''}/reverse`, { reason: '別の画面' })
  await page.reload()
  let checks = 0
  page.on('request', (q) => {
    if (q.url().endsWith('/bulk-reversal/check')) checks += 1
  })
  const reverse = page.getByRole('button', { name: 'まとめて取り消す' })
  const dialog = page.getByRole('dialog')
  const exclude = dialog.getByRole('button', { name: '1 件を選択から外す' })
  for (const name of names.slice(0, 3)) await row(page, name).getByRole('checkbox').check()
  await reverse.click()
  await dialog.getByLabel('取り消しの理由（必須）').fill('誤り')
  await expect(dialog.getByRole('button', { name: '3 件を取り消す' })).toBeEnabled()

  // 断られたら、取り消せない仕訳を示す。外すと、断られたことは消える
  await reverseElsewhere(0)
  await dialog.getByRole('button', { name: '3 件を取り消す' }).click()
  await expect(dialog.getByRole('alert')).toContainText('取り消せない仕訳が 1 件あります')
  await exclude.click()
  await expect(dialog.getByRole('button', { name: '2 件を取り消す' })).toBeEnabled()
  await expect(dialog.getByRole('alert')).toHaveCount(0)
  await expect(row(page, '私用 1')).toHaveCount(0)

  // 取り消した後には、確かめ直さない
  checks = 0
  await dialog.getByRole('button', { name: '2 件を取り消す' }).click()
  await expect(dialog).toBeHidden()
  await expect(row(page, '私用 2')).toHaveCount(0)
  await page.waitForLoadState('networkidle')
  expect(checks).toBe(0)

  // 選んだすべてを外すと、閉じて一覧を読み直す
  await row(page, '私用 4').getByRole('checkbox').check()
  await reverseElsewhere(3)
  await reverse.click()
  await exclude.click()
  await expect(dialog).toBeHidden()
  await expect(row(page, '私用 4')).toHaveCount(0)
})

test('仕訳帳で選んだ仕訳のうち、証憑の無い経費の扱いを決める', async () => {
  const group = page.getByRole('group', { name: 'まとめて決める' })
  const undecided = row(page, '決まっていない')
  const count = await undecided.count()
  expect(count).toBeGreaterThan(1)
  await undecided.first().getByRole('checkbox').check()
  await row(page, '売上高').first().getByRole('checkbox').check()
  await expect(group).toContainText('選んだ 2 件')
  await expect(group).toContainText('証憑の無い経費 1 件')
  await group.getByRole('button', { name: '紙で保管している' }).click()
  await expect(undecided).toHaveCount(count - 1)
  await expect(group).toContainText('選んだ 0 件')

  await page.getByRole('checkbox', { name: 'すべて選ぶ' }).check()
  await expect(group).toContainText(`選んだ ${await page.locator('tbody tr.pick-row').count()} 件`)
  await page.getByRole('checkbox', { name: 'すべて選ぶ' }).uncheck()
  await expect(group).toContainText('選んだ 0 件')
})

test('証憑を登録しながら、手入力の仕訳に結び付ける', async () => {
  const headers = () => ({ 'Idempotency-Key': crypto.randomUUID(), 'X-Actor': 'ui' })
  const send = async (path: string, data: unknown) => {
    const response = await page.request.post(`/api/books/v1${path}`, { data, headers: headers() })
    expect(response.ok(), await response.text()).toBe(true)
    return (await response.json()) as { id: string }
  }
  const partner_id = (await send('/partners', { name: '架空文房具' })).id
  const post = (description: string, entry_date: string, amount: number) =>
    send('/journal-entries', {
      entry_date,
      description,
      lines: [
        { side: 'DEBIT', account_code: 'supplies', amount, partner_id },
        { side: 'CREDIT', account_code: 'owner_contribution', amount },
      ],
    })
  await post('現金で買ったペン', '2026-07-01', 1210)
  const ink = await post('現金で買ったインク', '2026-07-02', 2310)
  await post('現金で買った紙', '2026-07-03', 3410)
  const ruler = await post('現金で買った定規', '2026-07-03', 3410)
  await page.reload()
  await menu(page, '証憑')
  const file = (name: string) => ({ name, mimeType: 'application/pdf', buffer: PDF })
  await page
    .getByTestId('document-files')
    .setInputFiles([file('pen.pdf'), file('ink.pdf'), file('paper.pdf')])
  const dialog = page.getByRole('dialog', { name: '証憑を登録' })
  const pens = dialog.getByRole('radio', { name: /現金で買ったペン/ })

  // 何も入れなくても選べる。選ぶと、空の欄に仕訳の値が入る
  await expect(dialog.getByRole('radio', { name: /結び付けない/ })).toBeChecked()
  await dialog.getByRole('radio', { name: /現金で買ったインク/ }).check()
  await expect(dialog.getByLabel('金額')).toHaveValue('2,310')
  await pens.check()
  await expect(dialog.getByLabel('取引日')).toHaveValue('2026-07-01')
  await expect(dialog.getByLabel('金額')).toHaveValue('1,210')
  await expect(dialog.getByLabel('取引先').locator('option:checked')).toHaveText('架空文房具')
  await dialog.getByRole('button', { name: '登録して結び付ける' }).click()

  // 先に入れた値は、仕訳を選んでも変わらない。金額が合う仕訳を、いちばん上に出す
  await expect(dialog.getByText('ink.pdf')).toBeVisible()
  await expect(dialog.getByLabel('金額')).toHaveValue('')
  await dialog.getByLabel('取引日').fill('2026-06-30')
  await dialog.getByLabel('金額').fill('2310')
  const second = dialog.getByRole('radio').nth(1)
  await expect(second).toHaveAccessibleName(/現金で買ったインク.*金額と一致/)
  await expect(second).toBeChecked()
  await dialog.getByLabel('仕訳を探す').fill('インク')
  await dialog.getByLabel('仕訳を探す').press('Enter')
  await expect(dialog.getByRole('radio')).toHaveCount(2)
  await second.check()
  await expect(dialog.getByLabel('取引日')).toHaveValue('2026-06-30')

  // 登録の前にほかの画面で取り消されたら、証憑も登録しない
  await send(`/journal-entries/${ink.id}/reverse`, { reason: '別の画面' })
  await dialog.getByRole('button', { name: '登録して結び付ける' }).click()
  await expect(dialog.getByRole('alert')).toContainText('打ち消された仕訳には結び付けられません')
  await dialog.getByRole('radio', { name: /結び付けない/ }).check()
  await expect(dialog.getByRole('radio')).toHaveCount(1)
  await expect(dialog.getByLabel('取引先')).toHaveValue('')
  await dialog.getByRole('button', { name: 'やめる' }).click()

  // 結び付けずに登録し、後から探す
  await expect(dialog.getByText('paper.pdf')).toBeVisible()
  await dialog.getByLabel('取引日').fill('2026-07-03')
  await dialog.getByLabel('金額').fill('3410')
  await dialog.getByLabel('取引先').selectOption({ label: '架空文房具' })
  await expect(
    dialog.getByRole('radio', { name: /現金で買った.*ほかにも同じ額の仕訳があります/ }),
  ).toBeChecked()
  await dialog.getByRole('radio', { name: /結び付けない/ }).check()
  await dialog.getByRole('button', { name: '登録する' }).click()
  await expect(dialog).toBeHidden()
  await expect(row(page, '1,210')).not.toContainText('なし')
  await expect(row(page, '2,310')).toHaveCount(0)
  await pick(page, '3,410')
  await expect(row(page, '3,410')).toContainText('なし')
  await page.getByRole('button', { name: '仕訳に結び付ける' }).click()
  const link = page.getByRole('dialog', { name: '仕訳に結び付ける' })
  await expect(link.getByRole('button', { name: '結び付ける' })).toBeDisabled()
  await expect(link.getByRole('region', { name: '未仕訳の取引' })).toContainText('ありません')
  // ほかの画面で取り消された仕訳は、断られた後に候補から消える
  await link.getByRole('radio', { name: /現金で買った定規/ }).check()
  await send(`/journal-entries/${ruler.id}/reverse`, { reason: '別の画面' })
  await link.getByRole('button', { name: '結び付ける' }).click()
  await expect(link.getByRole('alert')).toContainText('打ち消された仕訳には結び付けられません')
  await link.getByRole('radio', { name: /現金で買った紙/ }).check()
  await expect(link.getByRole('radio', { name: /現金で買った定規/ })).toHaveCount(0)
  await link.getByRole('button', { name: '結び付ける' }).click()
  await expect(link).toBeHidden()
  await expect(row(page, '3,410')).not.toContainText('なし')
})

/** 領収書の PDF。 */
const receipt = (name: string, day: string, ...lines: string[]) => ({
  name,
  mimeType: 'application/pdf',
  buffer: textPdf('領収書', ...(day ? [`発行日：${day}`] : []), ...lines),
})

/** 証憑の登録のダイアログで、よく使う欄。 */
const registration = () => {
  const dialog = page.getByRole('dialog', { name: '証憑を登録' })
  const amounts = dialog.getByRole('group', { name: 'PDF から読んだ金額' }).getByRole('button')
  return {
    dialog,
    day: dialog.locator('input[type=date]'),
    amount: dialog.getByRole('textbox', { name: '金額' }),
    days: dialog.getByRole('group', { name: 'PDF から読んだ取引日' }).getByRole('button'),
    amounts,
    plain: dialog.getByRole('radio', { name: /結び付けない/ }),
    chosen: dialog.getByRole('radio', { checked: true }),
    notes: dialog.getByText('確かめてください'),
    /** 今のファイルを登録せずに、次のファイルに進む。 */
    next: async (name: string) => {
      await dialog.getByRole('button', { name: 'やめる' }).click()
      await expect(dialog.getByText(name)).toBeVisible()
    },
  }
}

/** 損益を変えない仕訳を作る。 */
async function addEntry(description: string, entry_date: string, ...amounts: number[]) {
  const total = amounts.reduce((a, b) => a + b, 0)
  const response = await page.request.post('/api/books/v1/journal-entries', {
    data: {
      entry_date,
      description,
      lines: [
        ...amounts.map((amount) => ({ side: 'DEBIT', account_code: 'owner_draw', amount })),
        { side: 'CREDIT', account_code: 'owner_contribution', amount: total },
      ],
    },
    headers: { 'Idempotency-Key': crypto.randomUUID(), 'X-Actor': 'ui' },
  })
  expect(response.ok(), await response.text()).toBe(true)
}

test('PDF から読んだ取引日と金額を入れ、言い切れなければ確かめてもらう', async () => {
  await page.reload()
  const sent: string[] = []
  const record = (q: { method: () => string; url: () => string }) => {
    if (q.method() !== 'GET') sent.push(q.url())
  }
  page.on('request', record)
  await page
    .getByTestId('document-files')
    .setInputFiles([
      receipt('sure.pdf', '2026年7月8日', '小計　1,011円', '合計（税込）　1,112円'),
      receipt(
        'two.pdf',
        '2026年7月9日',
        '注文日：2026年7月8日',
        '合計　1,113円',
        'お支払金額　1,013円',
      ),
      { ...receipt('untitled.pdf', ''), buffer: textPdf('架空の控え', '合計　1,114円') },
      receipt('late.pdf', '2026年7月8日', '合計　1,115円'),
      { ...receipt('broken.pdf', ''), buffer: Buffer.from('%PDF-1.7 fictional') },
    ])
  const { dialog, day, amount, days, amounts, plain, notes, next } = registration()

  // 意味を言い切れる値には、案内を出さない
  await expect(day).toHaveValue('2026-07-08')
  await expect(amount).toHaveValue('1,112')
  await expect(notes).toHaveCount(0)
  await expect(plain).toBeChecked()

  // 候補が 2 つあっても先頭を入れ、確かめてもらう
  await next('two.pdf')
  await expect(day).toHaveValue('2026-07-09')
  await expect(amount).toHaveValue('1,013')
  await expect(days).toHaveText(['2026-07-09', '2026-07-08'])
  await expect(amounts).toHaveText(['1,013', '1,113'])
  await expect(notes).toHaveText(Array(2).fill('ほかの候補もあります。確かめてください'))
  // 選ばれている候補を押すと、値はそのままで、案内が消える。もう一度押すと外れる
  await amounts.first().click()
  await expect(amount).toHaveValue('1,013')
  await expect(notes).toHaveCount(1)
  await amounts.first().click()
  await expect(amount).toHaveValue('')
  await page.waitForLoadState('networkidle')
  await expect(amount).toHaveValue('')
  // 手で直しても、案内が消える
  await day.fill('2026-07-10')
  await expect(notes).toHaveCount(0)

  // 1 つでも、意味を言い切れなければ、入れたうえで確かめてもらう
  await next('untitled.pdf')
  await expect(amount).toHaveValue('1,114')
  await expect(notes).toHaveText(['確かめてください'])
  await dialog.getByRole('button', { name: 'PDF から入った金額を外す' }).click()
  await expect(amount).toHaveValue('')
  await expect(notes).toHaveCount(0)

  // 読み終わる前に利用者が入れた値と、消した欄は、変えない
  let finish = () => {}
  const held = new Promise<void>((resolve) => (finish = resolve))
  const WORKER = '**/assets/receipt.worker-*.js'
  await page.route(WORKER, async (route) => {
    await held
    await route.continue()
  })
  await next('late.pdf')
  await expect(dialog.getByText('読み取っています')).toBeVisible()
  await day.fill('2026-07-11')
  await amount.fill('5')
  await amount.fill('')
  finish()
  await expect(amounts).toHaveText(['1,115'])
  await expect(day).toHaveValue('2026-07-11')
  await expect(amount).toHaveValue('')
  await page.unroute(WORKER)

  // 読めないファイルも、入力して登録できる
  await next('broken.pdf')
  await expect(dialog.getByText('読み取っています')).toBeHidden()
  await expect(dialog.getByRole('group', { name: /PDF から読んだ/ })).toHaveCount(0)
  // 登録するまで、ファイルを送らない
  expect(sent).toEqual([])
  page.off('request', record)
  await day.fill('2026-07-11')
  await amount.fill('1301')
  await dialog.getByLabel('取引先').selectOption({ label: '架空文房具' })
  await dialog.getByRole('button', { name: '登録する' }).click()
  await expect(dialog).toBeHidden()
  await expect(row(page, '1,301')).toContainText('なし')

  // 仕訳の入力の途中では、先に見えていた日付を変えず、空の金額だけを入れる
  await menu(page, '仕訳帳')
  await page.getByRole('button', { name: '仕訳を登録' }).click()
  await page.locator('#entry-date').fill('2026-07-12')
  await page.getByRole('button', { name: '証憑を追加' }).click()
  await page
    .getByTestId('picker-file')
    .setInputFiles(receipt('glue.pdf', '2026年7月8日', '合計　1,100円'))
  const picker = page.getByRole('dialog', { name: '証憑を追加' })
  await expect(picker.getByRole('textbox', { name: '金額' })).toHaveValue('1,100')
  await expect(picker.locator('input[type=date]')).toHaveValue('2026-07-12')
  await expect(picker.getByText('入力中の内容の日付です。')).toBeVisible()
  await picker.getByRole('button', { name: '2026-07-08' }).click()
  await expect(picker.locator('input[type=date]')).toHaveValue('2026-07-08')
  await page.keyboard.press('Escape')
  await expect(picker).toBeHidden()
  await page.getByRole('button', { name: 'やめる' }).click()
})

test('金額が一致する仕訳を、初めから選ぶ', async () => {
  await addEntry('照合 1', '2026-08-05', 2801)
  await addEntry('照合 遠い', '2026-09-20', 4001)
  await addEntry('照合 近い', '2026-08-06', 4001)
  await addEntry('照合 離れた日', '2026-02-01', 5001)
  await addEntry('照合 翌月', '2026-09-10', 5501)
  await addEntry('照合 行だけ', '2026-08-05', 6001, 440)
  await addEntry('照合 手数料', '2026-08-04', 9001, 331)
  await addEntry('照合 先頭', '2026-08-05', 7001)
  await addEntry('照合 次', '2026-08-05', 7701)
  await addEntry('照合 手入力', '2026-08-05', 8001)
  await menu(page, '証憑')
  const AUGUST = '2026年8月3日'
  await page
    .getByTestId('document-files')
    .setInputFiles([
      receipt('one.pdf', AUGUST, '合計　3,301円', 'お支払金額　2,801円'),
      receipt('again.pdf', AUGUST, '合計　2,801円'),
      receipt('twins.pdf', AUGUST, '合計　4,001円'),
      receipt('far.pdf', AUGUST, '合計　5,001円'),
      receipt('distant.pdf', AUGUST, '合計　5,001円', 'お支払金額　9,903円'),
      receipt('later.pdf', AUGUST, '合計　5,501円', 'お支払金額　9,904円'),
      receipt('undated.pdf', '', '合計　5,001円'),
      receipt('line.pdf', AUGUST, '合計　6,001円'),
      receipt('fee.pdf', AUGUST, 'お支払金額　2,811円', '合計　3,311円', 'その他の額　331円'),
      receipt('both.pdf', AUGUST, '合計　7,701円', 'お支払金額　7,001円'),
      receipt('second.pdf', AUGUST, '合計　4,001円', 'お支払金額　9,901円'),
      receipt('typed.pdf', AUGUST, '合計　9,902円'),
    ])
  const { dialog, day, amount, amounts, plain, chosen, notes, next } = registration()
  const warning = /日付が離れています|ほかにも同じ額/

  // 一致した仕訳を選ぶ。一致した金額は、候補が 2 つあっても確かめなくてよい
  await expect(chosen).toHaveAccessibleName(/照合 1.*PDF の金額と一致/)
  await expect(chosen).not.toHaveAccessibleName(warning)
  await expect(amount).toHaveValue('2,801')
  await expect(notes).toHaveCount(0)
  // 別の候補を押すと外し、その金額で選び直す
  await amounts.filter({ hasText: '3,301' }).click()
  await expect(amount).toHaveValue('3,301')
  await expect(plain).toBeChecked()
  await amounts.filter({ hasText: '2,801' }).click()
  await expect(chosen).toHaveAccessibleName(/照合 1/)
  // 金額を外すと仕訳も外れ、どちらも入れ直さない
  await dialog.getByRole('button', { name: 'PDF から入った金額を外す' }).click()
  await expect(amount).toHaveValue('')
  await expect(plain).toBeChecked()
  await page.waitForLoadState('networkidle')
  await expect(amount).toHaveValue('')
  await expect(plain).toBeChecked()
  await dialog.getByRole('radio', { name: /照合 1/ }).check()
  await expect(amount).toHaveValue('2,801')
  // 仕訳から入った値が PDF の候補と違えば、示す
  await dialog.getByRole('button', { name: 'PDF から入った取引日を外す' }).click()
  await expect(day).toHaveValue('2026-08-05')
  await expect(dialog.getByText('PDF と違います')).toHaveText('仕訳の日付です。PDF と違います')
  await dialog.getByLabel('取引先').selectOption({ label: '架空文房具' })
  await dialog.getByRole('button', { name: '登録して結び付ける' }).click()

  // 証憑のある仕訳だけなら選ばず、理由を示す
  await expect(dialog.getByText('again.pdf')).toBeVisible()
  await expect(chosen).toHaveAccessibleName(/結び付けない.*同じ額の仕訳には、もう証憑があります/)
  await expect(amount).toHaveValue('2,801')

  // 同じ額が 2 件なら、日付の近いほうを選ぶ
  await next('twins.pdf')
  await expect(chosen).toHaveAccessibleName(/照合 近い.*ほかにも同じ額の仕訳があります/)
  await expect(dialog.getByRole('radio').nth(1)).toBeChecked()
  // 取引日を直すと、選び直す
  await day.fill('2026-09-18')
  await expect(chosen).toHaveAccessibleName(/照合 遠い/)
  await day.fill('2026-08-03')
  await expect(chosen).toHaveAccessibleName(/照合 近い/)
  // 自分で「結び付けない」を選んだら、金額や取引日を変えても戻らない
  await plain.check()
  await amount.fill('8001')
  await day.fill('2026-08-04')
  await page.waitForTimeout(900)
  await expect(plain).toBeChecked()

  await next('far.pdf')
  await expect(chosen).toHaveAccessibleName(/照合 離れた日.*日付が離れています/)
  // 先頭でない金額が、ずっと前の仕訳と一致しただけなら、替えない。候補を押せば選ぶ
  await next('distant.pdf')
  await expect(amounts).toHaveText(['9,903', '5,001'])
  await page.waitForLoadState('networkidle')
  await expect(amount).toHaveValue('9,903')
  await expect(plain).toBeChecked()
  await expect(notes).toHaveText(['ほかの候補もあります。確かめてください'])
  await amounts.last().click()
  await expect(chosen).toHaveAccessibleName(/照合 離れた日.*日付が離れています/)
  // 翌月の支払いなら替えるが、確かめてもらう
  await next('later.pdf')
  await expect(chosen).toHaveAccessibleName(/照合 翌月.*日付が離れています/)
  await expect(amount).toHaveValue('5,501')
  await expect(notes).toHaveText(['ほかの候補もあります。確かめてください'])
  await next('undated.pdf')
  await expect(chosen).toHaveAccessibleName(/照合 離れた日.*取引日が分かりません/)
  await next('line.pdf')
  await expect(chosen).toHaveAccessibleName(/照合 行だけ.*仕訳の一部の額と一致/)
  await expect(amount).toHaveValue('6,001')

  // 先頭でない金額が、関係のない仕訳の手数料と一致しても、替えない。候補を押せば選ぶ
  await next('fee.pdf')
  await expect(amounts).toHaveText(['2,811', '3,311', '331'])
  await page.waitForLoadState('networkidle')
  await expect(amount).toHaveValue('2,811')
  await expect(plain).toBeChecked()
  await amounts.last().click()
  await expect(chosen).toHaveAccessibleName(/照合 手数料.*仕訳の一部の額と一致/)

  // 2 つの金額がそれぞれ一致すれば、先頭を選ぶ。先頭が一致しなければ、一致した金額に替える
  await next('both.pdf')
  await expect(chosen).toHaveAccessibleName(/照合 先頭/)
  await expect(amount).toHaveValue('7,001')
  await next('second.pdf')
  await expect(chosen).toHaveAccessibleName(/照合 近い/)
  await expect(amount).toHaveValue('4,001')
  await expect(notes).toHaveText(['ほかの候補もあります。確かめてください'])
  // 取引日を直して一致しなくなれば、先頭の金額に戻す
  await day.fill('2026-12-01')
  await expect(amount).toHaveValue('9,901')
  await expect(plain).toBeChecked()

  // 手で入れた金額でも、入力が落ち着いてから選ぶ
  await next('typed.pdf')
  await expect(amount).toHaveValue('9,902')
  await expect(plain).toBeChecked()
  const asked: string[] = []
  page.on('request', (q) => {
    if (q.url().includes('/document-match')) asked.push(new URL(q.url()).search)
  })
  await amount.fill('')
  await amount.pressSequentially('8001', { delay: 50 })
  await expect(chosen).toHaveAccessibleName(/照合 手入力.*金額と一致/)
  await expect(amount).toHaveValue('8001')
  expect(asked).toEqual(['?amount=8001&date=2026-08-03'])
  await dialog.getByRole('button', { name: 'やめる' }).click()
  await expect(dialog).toBeHidden()
})

test('決算に使う税マスタの値と出典を見る', async () => {
  await menu(page, 'マスタ')
  await page.getByRole('tab', { name: '税マスタ' }).click()
  await page.getByLabel('種類の検索').fill('消費税率')
  await page.getByRole('button', { name: '消費税率' }).click()
  const rule = page.getByRole('region', { name: '消費税率' })
  await expect(rule.getByRole('row', { name: '標準税率、合計 10%' }).first()).toBeVisible()
  await expect(rule.getByRole('link', { name: /国税庁|財務省/ }).first()).toBeVisible()
})

test('バックアップを保存する', async () => {
  await page.getByRole('button', { name: 'バックアップ' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByRole('button', { name: '今の内容を保存する' }).click()
  await expect(dialog.getByText('決算の分を保存しました')).toBeVisible()
  await expect(dialog.getByText('申告の分を保存しました')).toBeVisible()
  await expect(dialog.getByRole('cell', { name: '決算と申告' })).toBeVisible()
  await dialog.getByRole('button', { name: '閉じる' }).click()
})

test('毎月の自動のバックアップに失敗すると、どちらの画面にも知らせ、取り直せる', async () => {
  const MONTHLY = '**/api/books/v1/backups/monthly'
  const FAILED = /決算の、12月の自動のバックアップに失敗しました。/
  const failed = {
    month: '2026-12',
    state: 'FAILED',
    reason: '証憑の保管場所に接続できません',
    excluded_count: 0,
  }
  await page.route(MONTHLY, (route) =>
    route.request().method() === 'GET' ? route.fulfill({ json: failed }) : route.fallback(),
  )
  await page.reload()
  await expect(page.getByRole('alert')).toContainText(FAILED)
  await expect(page.getByRole('alert')).toContainText('証憑の保管場所に接続できません')
  await page.getByRole('link', { name: '申告', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText(FAILED)
  await page.unroute(MONTHLY)
  await page.getByRole('button', { name: 'もう一度取る' }).click()
  await expect(page.getByRole('alert')).toHaveCount(0)
  await page.getByRole('link', { name: '決算', exact: true }).click()
  await page.getByRole('button', { name: 'バックアップ' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByText(/決算の \d+月の分：保存済み/)).toBeVisible()
  await expect(dialog.getByRole('cell', { name: /-monthly$/ })).toHaveCount(1)
  await dialog.getByRole('button', { name: '閉じる' }).click()
})

test('バックアップに入れられなかった証憑を示し、直すか、無いことを記録する', async () => {
  const BROKEN = '**/api/books/v1/backups/broken-documents'
  const item = {
    document_id: 'a',
    label: '領収書',
    file_name: 'a.pdf',
    transaction_date: '2026-04-01',
    amount: 5500,
    counterparty: '架空商店',
    reason: 'DAMAGED',
    is_repaired: false,
  }
  const other = { ...item, document_id: 'b', file_name: 'b.pdf', reason: 'MISSING' }
  let items = [item, other]
  await page.route(BROKEN, (route) => {
    if (route.request().method() === 'POST') items = [{ ...item, is_repaired: true }, other]
    return route.fulfill({ json: { items } })
  })
  const recorded: string[] = []
  await page.route(`${BROKEN}/*/lost`, (route) => {
    recorded.push(route.request().url())
    items = [{ ...item, is_repaired: true }]
    return route.fulfill({ json: { items } })
  })
  await page.reload()
  const notice = page.getByRole('region', { name: '決算の、バックアップに入っていない証憑' })
  await expect(notice).toContainText('証憑 2 件が入っていません')
  await expect(notice).toContainText('架空商店、5,500 円、a.pdf：壊れている')
  await notice.getByLabel('同じファイルを選ぶ').setInputFiles({
    name: 'a.pdf',
    mimeType: 'application/pdf',
    buffer: PDF,
  })
  await expect(notice).toContainText('直りました。バックアップを取り直してください。')
  await notice.getByRole('button', { name: '元のファイルが無いことを確かめた' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('b.pdf')
  await dialog.getByRole('button', { name: '記録する' }).click()
  await expect(notice).toContainText('証憑 1 件が入っていません')
  expect(recorded[0]).toContain('/broken-documents/b/lost')
  items = []
  await notice.getByRole('button', { name: '決算のバックアップを取り直す' }).click()
  await expect(notice).toHaveCount(0)
  await page.unroute(BROKEN)
  await page.unroute(`${BROKEN}/*/lost`)
})

test('書類とデータの全体を、ZIP でダウンロードする', async () => {
  await page.getByRole('button', { name: 'バックアップ' }).click()
  const zip = page.getByRole('region', { name: 'ZIP のダウンロード' })
  await expect(zip).toContainText('暗号化されません')
  const [file] = await Promise.all([
    page.waitForEvent('download'),
    zip.getByRole('button', { name: 'ZIP をダウンロード' }).click(),
  ])
  expect(file.suggestedFilename()).toMatch(/^kakuteishinkoku-\d{8}-\d{6}\.zip$/)
  expect(await file.failure()).toBeNull()
  // 目次の後ろにある、ZIP の終わりの印
  expect(
    readFileSync(await file.path())
      .subarray(-22, -18)
      .toString(),
  ).toBe('PK\u0005\u0006')
  await expect(zip.getByRole('status')).toContainText('ZIP を渡し終えました')
  await expect(zip.getByRole('status')).toContainText('決算を締めていないので')

  // 接続できないサービスと、読めない証憑は、確かめてから除く
  const EXPORTS = '**/api/export/v1/exports'
  const asked: unknown[] = []
  await page.route(EXPORTS, async (route) => {
    asked.push(route.request().postDataJSON())
    const response = await route.fetch()
    const made = (await response.json()) as object
    if (asked.length > 1) return route.fulfill({ response })
    const problem = {
      service: 'books',
      key: 'a',
      label: '領収書',
      reason: 'MISSING',
      file_name: 'a.pdf',
      transaction_date: '2026-04-01',
      amount: 5500,
      counterparty: '架空商店',
    }
    const changed = { state: 'NEEDS_CONFIRMATION', unavailable: ['filing'], problems: [problem] }
    await page.route(`${EXPORTS}/*`, (status) => status.fulfill({ json: { ...made, ...changed } }))
    return route.fulfill({ status: 201, json: { ...made, ...changed } })
  })
  await zip.getByRole('button', { name: 'ZIP をダウンロード' }).click()
  await expect(zip.getByRole('alert')).toContainText('申告のサービスに接続できません')
  await expect(zip.getByRole('alert')).toContainText('架空商店、5,500 円、a.pdf（保管場所に無い）')
  await page.unroute(`${EXPORTS}/*`)
  const [partial] = await Promise.all([
    page.waitForEvent('download'),
    zip.getByRole('button', { name: 'これらを除いて出力する' }).click(),
  ])
  expect(partial.suggestedFilename()).toContain('-books-only.zip')
  expect(asked[1]).toEqual({ services: ['books'], allowed: [{ service: 'books', key: 'a' }] })
  await expect(zip.getByRole('status')).toContainText('決算の分だけです')
  await page.unroute(EXPORTS)

  // 途中で export が起動し直しても、進行中のまま止まらない
  await page.route(`${EXPORTS}/*`, (route) =>
    route.fulfill({
      status: 404,
      contentType: 'application/problem+json',
      json: {
        type: '/problems/not-found',
        title: '出力がありません',
        status: 404,
        code: 'not_found',
        errors: [],
      },
    }),
  )
  await zip.getByRole('button', { name: 'ZIP をダウンロード' }).click()
  await expect(zip.getByText('ダウンロードが終わったかを確かめられません')).toBeVisible()
  await expect(zip.getByRole('button', { name: 'ZIP をダウンロード' })).toBeEnabled()
  await expect(zip.getByText('ダウンロードしています')).toHaveCount(0)
  await page.unroute(`${EXPORTS}/*`)
  // わざと返した 404 だけを、ブラウザの記録から除く
  expect(problems.splice(0).filter((x) => !x.includes('404'))).toEqual([])
  await page.getByRole('dialog').getByRole('button', { name: '閉じる' }).click()
})

test('ホームに残りの作業が出る', async () => {
  await menu(page, 'ホーム')
  // まとめて取り消した仕訳の取引も、未仕訳に戻っている
  await expect(row(page, '未仕訳の取引')).toContainText('4 件')
  await expect(row(page, '証憑の無い経費')).toBeVisible()
  await expect(page.locator('.figures')).toContainText('所得57,540')
  expect(problems).toEqual([])
})
