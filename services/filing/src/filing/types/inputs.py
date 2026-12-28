"""申告情報の種類と項目。

どの種類も、content_json にこの形で入れる。控除や所得の項目は改正で変わるので、列にしない。
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Any, Literal, Self

from pydantic import AfterValidator, Field, model_validator
from service_platform.api import Input, Output
from service_platform.problems import text_pattern

from filing.types.documents import DocumentRef
from filing.types.values import PersonalInput, Yen
from filing.types.years import IncomeKind

Text = Annotated[str, Field(max_length=100)]
Name = Annotated[str, Field(min_length=1, max_length=50)]
Day = Annotated[date, Field(strict=False)]
PostalCode = Annotated[
    str,
    text_pattern(r"^[0-9]{3}-?[0-9]{4}$", "7 桁の数字で入力してください（例：100-0000）"),
    AfterValidator(lambda x: x if "-" in x else f"{x[:3]}-{x[3:]}"),
]
Phone = Annotated[
    str,
    text_pattern(
        r"^0[0-9]{1,4}-[0-9]{1,4}-[0-9]{3,4}$",
        "ハイフンで区切って入力してください（例：03-0000-0000）",
    ),
]
Disability = Literal["NONE", "GENERAL", "SPECIAL"]


class RefundAccount(Input):
    """還付金の受取口座。"""

    bank_name: Name
    branch_name: Text = ""
    # ゆうちょ銀行では使わない
    account_type: Literal["ORDINARY", "CURRENT", "TAX_RESERVE", "SAVINGS"] | None = None
    # ゆうちょ銀行では、通帳の番号
    account_number: Annotated[
        str, text_pattern(r"^[0-9]{1,8}$", "8 桁までの数字で入力してください")
    ]
    # ゆうちょ銀行だけ。通帳の記号
    postal_symbol: (
        Annotated[str, text_pattern(r"^[0-9]{5}$", "5 桁の数字で入力してください")] | None
    ) = None

    @property
    def is_postal(self) -> bool:
        return "ゆうちょ" in self.bank_name

    @model_validator(mode="after")
    def _fits_bank(self) -> Self:
        if not self.is_postal and self.account_type is None:
            raise ValueError("預金の種類を選んでください")
        if not self.is_postal and self.postal_symbol is not None:
            raise ValueError("記号は、ゆうちょ銀行だけに入力できます")
        return self


class TaxpayerInput(PersonalInput):
    type: Literal["TAXPAYER"] = "TAXPAYER"
    name: Name
    name_kana: Name
    postal_code: PostalCode
    address: Annotated[str, Field(min_length=1, max_length=100)]
    # 翌年 1 月 1 日の住所。今の住所と同じなら空
    january_address: Text | None = None
    birth_date: Day
    occupation: Text = ""
    phone: Phone | None = None
    tax_office: Annotated[str, Field(min_length=1, max_length=20)]
    refund_account: RefundAccount | None = None
    # e-Tax の利用者識別番号
    etax_user_id: (
        Annotated[str, text_pattern(r"^[0-9]{16}$", "16 桁の数字で入力してください")] | None
    ) = None
    # 住民税と事業税に関する事項
    resident_tax_collection: Literal["WITHHELD", "SELF"] | None = None
    has_other_prefecture_office: bool = False
    business_tax_exempt_amount: Yen | None = None


class BusinessInput(PersonalInput):
    type: Literal["BUSINESS"] = "BUSINESS"
    trade_name: Text = ""
    trade_name_kana: Text = ""
    business_type: Text = ""
    # 事業所の所在地と電話番号。住所と同じなら空
    office_address: Text | None = None
    office_phone: Phone | None = None
    association: Text = ""
    accountant_name: Text = ""
    special_circumstances: Annotated[str, Field(max_length=300)] = ""
    # 前々年分の事業所得と不動産所得の総収入金額のうち、大きい方
    revenue_two_years_ago_amount: Yen | None = None


class SourceAsset(Input):
    """譲渡所得のもとにした、決算の固定資産の売却。"""

    name: str
    disposed_on: Day
    proceeds_amount: int
    book_amount: int
    expense_amount: int


class OtherIncomeInput(PersonalInput):
    type: Literal["OTHER_INCOME"] = "OTHER_INCOME"
    kind: IncomeKind
    payer_name: Text = ""
    # 第二表の「所得の内訳」に書く
    payer_place: Text = ""
    description: Text = ""
    revenue_amount: Yen
    # 必要経費、取得費と譲渡費用、負債の利子など、収入から引く額
    expense_amount: Yen = 0
    withheld_amount: Yen = 0
    unpaid_withheld_amount: Yen = 0
    # 譲渡だけ。持っていた期間が 5 年以下なら SHORT
    term: Literal["SHORT", "LONG"] | None = None
    # 総合課税の配当だけ
    dividend_credit: Literal["STOCK", "INVESTMENT_TRUST", "NONE"] | None = None
    # 不動産だけ。土地を取得するための借入金の利子
    land_loan_interest_amount: Yen = 0
    # 上場株式等の譲渡だけ。金融商品取引業者を通じた売却か
    is_through_broker: bool = True
    source_asset: SourceAsset | None = None

    @model_validator(mode="after")
    def _fits_kind(self) -> Self:
        if self.kind != "TRANSFER" and not self.payer_name:
            raise ValueError("支払者を入力してください")
        if (self.kind == "TRANSFER") != (self.term is not None):
            raise ValueError("譲渡では、持っていた期間を選んでください")
        if (self.kind == "DIVIDEND") != (self.dividend_credit is not None):
            raise ValueError("総合課税の配当では、配当控除の区分を選んでください")
        if self.land_loan_interest_amount and self.kind != "REAL_ESTATE":
            raise ValueError("土地の借入金の利子は、不動産所得だけに入力できます")
        if self.source_asset and self.kind != "TRANSFER":
            raise ValueError("固定資産の売却は、譲渡所得だけに結び付けられます")
        return self


DeductionKind = Literal[
    "SOCIAL_INSURANCE",
    "MUTUAL_AID",
    "LIFE_NEW",
    "LIFE_OLD",
    "PENSION_NEW",
    "PENSION_OLD",
    "MEDICAL_CARE",
    "EARTHQUAKE",
    "OLD_LONG_TERM",
    "DONATION",
    "MEDICAL",
    "CASUALTY",
    "SINGLE_PARENT",
    "WIDOW",
    "WORKING_STUDENT",
    "DISABLED",
]
# 支払った額の代わりに、本人の区分だけを持つ
PERSONAL_KINDS = ("SINGLE_PARENT", "WIDOW", "WORKING_STUDENT", "DISABLED")
# 年分に 1 行だけの種類
SINGLE_DEDUCTIONS = (*PERSONAL_KINDS, "MEDICAL", "CASUALTY")


class DeductionInput(PersonalInput):
    type: Literal["DEDUCTION"] = "DEDUCTION"
    kind: DeductionKind
    payee_name: Text = ""
    payee_address: Text = ""
    # 医療費と雑損では、支払った医療費と損失の額
    amount: Yen = 0
    # 保険料と掛金だけ。勤務先の年末調整で控除を受けた額
    year_end_adjusted_amount: Yen = 0
    # 保険金などで補われた額
    reimbursed_amount: Yen = 0
    # 雑損だけ。災害関連支出の額と、第二表に書く原因、損害の日、資産の種類
    disaster_related_amount: Yen = 0
    casualty_cause: Annotated[str, Field(max_length=15)] = ""
    casualty_on: Day | None = None
    casualty_asset: Annotated[str, Field(max_length=30)] = ""
    # 医療費だけ。セルフメディケーション税制を使うか
    is_self_medication: bool = False
    # 寄附金だけ。住民税の欄に書くための、寄附先の区分
    donation_recipient: (
        Literal["HOMETOWN", "COMMUNITY_CHEST", "PREFECTURE", "CITY", "OTHER"] | None
    ) = None
    # 障害者だけ
    disability: Literal["GENERAL", "SPECIAL"] | None = None
    # 勤労学生だけ。勤労によらない所得が、上限以下であること
    is_requirement_confirmed: bool = False

    @model_validator(mode="after")
    def _fits_kind(self) -> Self:
        is_personal = self.kind in PERSONAL_KINDS
        if is_personal == (self.amount > 0):
            raise ValueError(
                "この種類には、額を入力できません" if is_personal else "額を入力してください"
            )
        if not is_personal and self.kind not in SINGLE_DEDUCTIONS and not self.payee_name:
            raise ValueError("支払先か、保険料の種類を入力してください")
        if self.year_end_adjusted_amount and self.kind in (*SINGLE_DEDUCTIONS, "DONATION"):
            raise ValueError("年末調整で控除を受けた額は、保険料と掛金だけに入力できます")
        if self.year_end_adjusted_amount > self.amount:
            raise ValueError("年末調整で控除を受けた額が、支払った額より多い額です")
        if (self.kind == "DONATION") != (self.donation_recipient is not None):
            raise ValueError("寄附金では、寄附先の区分を選んでください")
        if (self.kind == "DISABLED") != (self.disability is not None):
            raise ValueError("障害者控除では、区分を選んでください")
        if self.reimbursed_amount and self.kind not in ("MEDICAL", "CASUALTY"):
            raise ValueError("補われた額は、医療費と雑損だけに入力できます")
        if self.disaster_related_amount and self.kind != "CASUALTY":
            raise ValueError("災害関連支出の額は、雑損だけに入力できます")
        if self.kind != "CASUALTY" and (
            self.casualty_cause or self.casualty_on or self.casualty_asset
        ):
            raise ValueError("損害の原因、日、資産の種類は、雑損だけに入力できます")
        if self.is_self_medication and self.kind != "MEDICAL":
            raise ValueError("セルフメディケーション税制は、医療費だけで選べます")
        if (self.kind == "WORKING_STUDENT") != self.is_requirement_confirmed:
            raise ValueError("勤労によらない所得が上限以下であることを、確かめてください")
        return self


class FamilyInput(PersonalInput):
    """生計を一にする配偶者と親族、事業専従者。"""

    type: Literal["FAMILY"] = "FAMILY"
    name: Name
    name_kana: Text = ""
    # PARENT は、本人か配偶者の父母や祖父母など
    relation: Literal["SPOUSE", "PARENT", "OTHER"]
    # 書類に書く続柄
    relation_name: Annotated[str, Field(max_length=10)] = ""
    birth_date: Day
    # 合計所得金額。空のままでは計算できない
    income_amount: Yen | None = None
    disability: Disability = "NONE"
    lives_together: bool = True
    # 別に住んでいるときの住所
    address: Text | None = None
    is_family_employee: bool = False
    worked_months: Annotated[int, Field(ge=0, le=12)] = 0
    salary_amount: Yen = 0
    bonus_amount: Yen = 0
    withheld_amount: Yen = 0

    @model_validator(mode="after")
    def _fits_role(self) -> Self:
        amounts = (self.worked_months, self.salary_amount, self.bonus_amount, self.withheld_amount)
        if not self.is_family_employee and any(amounts):
            raise ValueError("従事月数と給与は、事業専従者だけに入力できます")
        return self


class PrepaymentInput(Input):
    type: Literal["PREPAYMENT"] = "PREPAYMENT"
    # 納めた額ではなく、通知された額
    amount: Yen


class UnpaidWithholdingInput(Input):
    """決算の後に入金があったときの、未納付の源泉徴収税額の修正。"""

    type: Literal["UNPAID_WITHHOLDING"] = "UNPAID_WITHHOLDING"
    # 決算の、支払者の行
    partner_ref: str
    remaining_amount: Yen


FilingInput = Annotated[
    TaxpayerInput
    | BusinessInput
    | OtherIncomeInput
    | DeductionInput
    | FamilyInput
    | PrepaymentInput
    | UnpaidWithholdingInput,
    Field(discriminator="type"),
]


class RegisteredInput(Output):
    id: str
    input: FilingInput
    documents: list[DocumentRef]


class DisposalSuggestion(Output):
    """決算の固定資産の売却から作る、譲渡所得の案。"""

    input: OtherIncomeInput
    # 登録した後に、決算の売却が変わったか、無くなった
    changed_input_id: str | None


class ClosingWithholding(Output):
    """決算の、源泉徴収された支払者ごとの額。"""

    partner_ref: str
    partner_name: str
    revenue_amount: int
    withheld_amount: int
    unpaid_amount: int


class InputList(Output):
    items: list[RegisteredInput]
    suggestions: list[DisposalSuggestion]
    # 元の売却が、今の決算に無い譲渡所得
    outdated_input_ids: list[str]
    withholdings: list[ClosingWithholding]


@dataclass(frozen=True)
class Inputs:
    """1 つの年分の申告情報を、種類ごとに分けたもの。"""

    ids: dict[str, list[str]]
    taxpayer: TaxpayerInput | None
    business: BusinessInput
    other_incomes: list[OtherIncomeInput]
    deductions: list[DeductionInput]
    family: list[FamilyInput]
    prepaid: int
    unpaid: dict[str, int]

    @staticmethod
    def of(items: Iterable[tuple[str, FilingInput]]) -> Inputs:
        ids: dict[str, list[str]] = defaultdict(list)
        found: dict[type, list[Any]] = defaultdict(list)
        for input_id, item in items:
            ids[item.type].append(input_id)
            found[type(item)].append(item)
        return Inputs(
            ids=ids,
            taxpayer=next(iter(found[TaxpayerInput]), None),
            business=next(iter(found[BusinessInput]), BusinessInput()),
            other_incomes=found[OtherIncomeInput],
            deductions=found[DeductionInput],
            family=found[FamilyInput],
            prepaid=sum(p.amount for p in found[PrepaymentInput]),
            unpaid={u.partner_ref: u.remaining_amount for u in found[UnpaidWithholdingInput]},
        )
