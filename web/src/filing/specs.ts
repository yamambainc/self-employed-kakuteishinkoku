import type { FilingSchemas } from '../api/client'
import type { FieldSpec } from '../components/FormDialog'
import { LOSS_KINDS } from './context'
import { INCOME_KINDS } from './Settings'

type Values = Record<string, string>
const is =
  (name: string, ...wanted: string[]) =>
  (v: Values) =>
    wanted.includes(v[name] ?? '')

export type InputType = FilingSchemas['RegisteredInput']['input']['type']

export const ACCOUNT_TYPES: [string, string][] = [
  ['ORDINARY', '普通'],
  ['CURRENT', '当座'],
  ['TAX_RESERVE', '納税準備'],
  ['SAVINGS', '貯蓄'],
]

/** ゆうちょ銀行は、振込用の店名と口座番号ではなく、通帳の記号と番号を書く。 */
const isPostal = (v: Record<string, string>): boolean => (v.bank_name ?? '').includes('ゆうちょ')
const isBank = (v: Record<string, string>): boolean => !!v.bank_name && !isPostal(v)

export const TAXPAYER: FieldSpec[] = [
  { name: 'name', label: '氏名', type: 'text', required: true },
  { name: 'name_kana', label: '氏名（カナ）', type: 'text', required: true },
  {
    name: 'postal_code',
    isCode: true,
    label: '郵便番号',
    type: 'text',
    required: true,
    placeholder: '100-0000',
  },
  { name: 'birth_date', label: '生年月日', type: 'date', required: true },
  { name: 'address', label: '住所（納税地）', type: 'text', required: true, full: true },
  {
    name: 'january_address',
    label: '翌年 1 月 1 日の住所。同じなら空',
    type: 'text',
    nullable: true,
    full: true,
  },
  {
    name: 'tax_office',
    label: '提出先の税務署',
    type: 'text',
    required: true,
    placeholder: '麹町',
  },
  { name: 'occupation', label: '職業', type: 'text' },
  {
    name: 'phone',
    isCode: true,
    label: '電話番号',
    type: 'text',
    nullable: true,
    placeholder: '03-0000-0000',
  },
  {
    name: 'etax_user_id',
    isCode: true,
    label: '利用者識別番号（16 桁）',
    type: 'text',
    nullable: true,
  },
  { name: 'bank_name', label: '還付金の受取口座の金融機関', type: 'text' },
  { name: 'branch_name', label: '支店', type: 'text', when: isBank },
  {
    name: 'account_type',
    label: '預金の種類',
    type: 'select',
    options: ACCOUNT_TYPES,
    required: true,
    nullable: true,
    when: isBank,
  },
  {
    name: 'account_number',
    isCode: true,
    label: '口座番号',
    type: 'text',
    required: true,
    when: isBank,
  },
  {
    name: 'postal_symbol',
    isCode: true,
    label: '通帳の記号（5 桁）',
    type: 'text',
    required: true,
    nullable: true,
    when: isPostal,
  },
  {
    name: 'account_number',
    isCode: true,
    label: '通帳の番号',
    type: 'text',
    required: true,
    when: isPostal,
  },
  {
    name: 'resident_tax_collection',
    label: '給与以外の所得の住民税の納め方（給与もある人だけ）',
    type: 'select',
    nullable: true,
    options: [
      ['WITHHELD', '給与から差し引く'],
      ['SELF', '自分で納付'],
    ],
  },
  {
    name: 'business_tax_exempt_amount',
    label: '事業税が非課税の所得',
    type: 'yen',
    nullable: true,
  },
  {
    name: 'has_other_prefecture_office',
    label: 'ほかの都道府県に事務所や事業所がある',
    type: 'check',
  },
]

export const BUSINESS: FieldSpec[] = [
  { name: 'trade_name', label: '屋号', type: 'text' },
  { name: 'trade_name_kana', label: '屋号（カナ）', type: 'text' },
  { name: 'business_type', label: '業種', type: 'text' },
  { name: 'association', label: '加入団体', type: 'text' },
  {
    name: 'office_address',
    label: '事業所の所在地。住所と同じなら空',
    type: 'text',
    nullable: true,
    full: true,
  },
  { name: 'office_phone', isCode: true, label: '事業所の電話番号', type: 'text', nullable: true },
  { name: 'accountant_name', label: '依頼している税理士', type: 'text' },
  {
    name: 'revenue_two_years_ago_amount',
    label: '前々年の事業と不動産の収入のうち、多い方',
    type: 'yen',
    nullable: true,
  },
  { name: 'special_circumstances', label: '本年中の特殊事情', type: 'area', full: true },
]

const KIND_NAMES = Object.fromEntries(INCOME_KINDS)
export const incomeName = (kind: string): string => KIND_NAMES[kind] ?? kind

export const otherIncome = (kinds: string[]): FieldSpec[] => [
  {
    name: 'kind',
    label: '所得の種類',
    type: 'select',
    required: true,
    options: kinds.map((k): [string, string] => [k, incomeName(k)]),
  },
  {
    name: 'payer_name',
    label: '支払者',
    type: 'text',
    required: true,
    when: (v) => v.kind !== 'TRANSFER',
  },
  { name: 'description', label: '種目や内容', type: 'text' },
  {
    name: 'payer_place',
    label: '支払者の法人番号か所在地',
    type: 'text',
    when: (v) => v.kind !== 'TRANSFER',
  },
  { name: 'revenue_amount', label: '収入金額', type: 'yen', required: true },
  {
    name: 'expense_amount',
    label: '必要経費、取得費など',
    type: 'yen',
    when: (v) => !['SALARY', 'PUBLIC_PENSION', 'INTEREST'].includes(v.kind ?? ''),
  },
  {
    name: 'term',
    label: '持っていた期間',
    type: 'select',
    required: true,
    nullable: true,
    when: is('kind', 'TRANSFER'),
    options: [
      ['SHORT', '5 年以下（短期）'],
      ['LONG', '5 年を超える（長期）'],
    ],
  },
  {
    name: 'dividend_credit',
    label: '配当控除の区分',
    type: 'select',
    required: true,
    nullable: true,
    when: is('kind', 'DIVIDEND'),
    options: [
      ['STOCK', '株式'],
      ['INVESTMENT_TRUST', '証券投資信託'],
      ['NONE', '対象外'],
    ],
  },
  {
    name: 'land_loan_interest_amount',
    label: '土地を取得するための借入金の利子',
    type: 'yen',
    when: is('kind', 'REAL_ESTATE'),
  },
  {
    name: 'is_through_broker',
    label: '金融商品取引業者を通じて売却した',
    type: 'check',
    when: is('kind', 'LISTED_STOCK'),
  },
  { name: 'withheld_amount', label: '源泉徴収税額', type: 'yen' },
  { name: 'unpaid_withheld_amount', label: 'うち未納付の額', type: 'yen' },
]

export const DEDUCTION_KINDS: [string, string][] = [
  ['SOCIAL_INSURANCE', '社会保険料'],
  ['MUTUAL_AID', '小規模企業共済等掛金'],
  ['LIFE_NEW', '生命保険料（新契約）'],
  ['LIFE_OLD', '生命保険料（旧契約）'],
  ['PENSION_NEW', '個人年金保険料（新契約）'],
  ['PENSION_OLD', '個人年金保険料（旧契約）'],
  ['MEDICAL_CARE', '介護医療保険料'],
  ['EARTHQUAKE', '地震保険料'],
  ['OLD_LONG_TERM', '旧長期損害保険料'],
  ['DONATION', '寄附金'],
  ['MEDICAL', '医療費'],
  ['CASUALTY', '雑損（災害、盗難など）'],
  ['SINGLE_PARENT', 'ひとり親'],
  ['WIDOW', '寡婦'],
  ['WORKING_STUDENT', '勤労学生'],
  ['DISABLED', '障害者（本人）'],
]
const DEDUCTION_NAMES = Object.fromEntries(DEDUCTION_KINDS)
const PERSONAL = ['SINGLE_PARENT', 'WIDOW', 'WORKING_STUDENT', 'DISABLED']
const NOT_PAYEE = [...PERSONAL, 'MEDICAL', 'CASUALTY', 'SOCIAL_INSURANCE', 'MUTUAL_AID']
export const isPersonal = (kind: string): boolean => PERSONAL.includes(kind)
const RECIPIENTS: [string, string][] = [
  ['HOMETOWN', '都道府県、市区町村（ふるさと納税）'],
  ['COMMUNITY_CHEST', '共同募金、日本赤十字社など'],
  ['PREFECTURE', '都道府県の条例で指定'],
  ['CITY', '市区町村の条例で指定'],
  ['OTHER', 'そのほか'],
]

export function deductionName(x: FilingSchemas['DeductionInput']): string {
  if (x.kind === 'DONATION' && x.donation_recipient === 'HOMETOWN') return '寄附金（ふるさと納税）'
  return DEDUCTION_NAMES[x.kind] ?? x.kind
}

/** 年末調整の額は、給与のある年分だけで入力する。 */
export const deduction = (hasSalary: boolean): FieldSpec[] => [
  { name: 'kind', label: '控除の種類', type: 'select', required: true, options: DEDUCTION_KINDS },
  {
    name: 'payee_name',
    label: '保険料の種類（国民年金など）',
    type: 'text',
    required: true,
    when: is('kind', 'SOCIAL_INSURANCE', 'MUTUAL_AID'),
  },
  {
    name: 'payee_name',
    label: '支払先',
    type: 'text',
    required: true,
    when: (v) => !!v.kind && !NOT_PAYEE.includes(v.kind),
  },
  {
    name: 'amount',
    label: '支払った額（雑損では、損失の額）',
    type: 'yen',
    required: true,
    when: (v) => !!v.kind && !isPersonal(v.kind),
  },
  {
    name: 'year_end_adjusted_amount',
    label: 'うち、勤務先の年末調整で控除を受けた額',
    type: 'yen',
    when: (v) =>
      hasSalary && !!v.kind && ![...PERSONAL, 'MEDICAL', 'CASUALTY', 'DONATION'].includes(v.kind),
  },
  {
    name: 'donation_recipient',
    label: '寄附先の区分',
    type: 'select',
    required: true,
    nullable: true,
    options: RECIPIENTS,
    when: is('kind', 'DONATION'),
  },
  { name: 'payee_address', label: '寄附先の所在地', type: 'text', when: is('kind', 'DONATION') },
  {
    name: 'reimbursed_amount',
    label: '保険金などで補われた額',
    type: 'yen',
    when: is('kind', 'MEDICAL', 'CASUALTY'),
  },
  {
    name: 'disaster_related_amount',
    label: 'うち災害関連支出の額',
    type: 'yen',
    when: is('kind', 'CASUALTY'),
  },
  { name: 'casualty_cause', label: '損害の原因', type: 'text', when: is('kind', 'CASUALTY') },
  {
    name: 'casualty_on',
    label: '損害を受けた日',
    type: 'date',
    nullable: true,
    when: is('kind', 'CASUALTY'),
  },
  {
    name: 'casualty_asset',
    label: '損害を受けた資産の種類',
    type: 'text',
    when: is('kind', 'CASUALTY'),
  },
  {
    name: 'is_self_medication',
    label: 'セルフメディケーション税制を使う',
    type: 'check',
    when: is('kind', 'MEDICAL'),
  },
  {
    name: 'disability',
    label: '障害者の区分',
    type: 'select',
    required: true,
    nullable: true,
    when: is('kind', 'DISABLED'),
    options: [
      ['GENERAL', '障害者'],
      ['SPECIAL', '特別障害者'],
    ],
  },
  {
    name: 'is_requirement_confirmed',
    label: '勤労によらない所得が、上限以下である',
    type: 'check',
    required: true,
    when: is('kind', 'WORKING_STUDENT'),
  },
]

export const RELATIONS: [string, string][] = [
  ['SPOUSE', '配偶者'],
  ['PARENT', '父母、祖父母など'],
  ['OTHER', '子など、そのほかの親族'],
]

export const FAMILY: FieldSpec[] = [
  { name: 'name', label: '氏名', type: 'text', required: true },
  { name: 'name_kana', label: '氏名（カナ）', type: 'text' },
  { name: 'relation', label: '関係', type: 'select', required: true, options: RELATIONS },
  { name: 'relation_name', label: '続柄', type: 'text', placeholder: '子' },
  { name: 'birth_date', label: '生年月日', type: 'date', required: true },
  {
    name: 'income_amount',
    label: 'その人の合計所得金額。無ければ 0',
    type: 'yen',
    required: true,
    nullable: true,
  },
  {
    name: 'disability',
    label: '障害者の区分',
    type: 'select',
    required: true,
    options: [
      ['NONE', '当たらない'],
      ['GENERAL', '障害者'],
      ['SPECIAL', '特別障害者'],
    ],
  },
  { name: 'lives_together', label: '同居している', type: 'check' },
  {
    name: 'address',
    label: '別に住んでいるときの住所',
    type: 'text',
    nullable: true,
    full: true,
    when: (v) => v.lives_together !== '1',
  },
  { name: 'is_family_employee', label: '事業専従者にする', type: 'check' },
  {
    name: 'worked_months',
    label: '従事した月数',
    type: 'number',
    required: true,
    when: is('is_family_employee', '1'),
  },
  { name: 'salary_amount', label: '給料', type: 'yen', when: is('is_family_employee', '1') },
  { name: 'bonus_amount', label: '賞与', type: 'yen', when: is('is_family_employee', '1') },
  {
    name: 'withheld_amount',
    label: '源泉徴収税額',
    type: 'yen',
    when: is('is_family_employee', '1'),
  },
]

export const LOSS: FieldSpec[] = [
  { name: 'origin_year', label: '損失が生じた年分', type: 'number', required: true },
  {
    name: 'kind',
    label: '損失の種類',
    type: 'select',
    required: true,
    options: Object.entries(LOSS_KINDS),
  },
  {
    name: 'origin_return_type',
    label: 'その年分の申告の種類',
    type: 'select',
    required: true,
    options: [
      ['BLUE', '青色'],
      ['WHITE', '白色'],
    ],
  },
  { name: 'amount', label: '繰り越した額', type: 'yen', required: true },
]
