"""取引先の型。"""

from datetime import date
from typing import Self

from pydantic import Field, model_validator
from service_platform.api import Input, Output
from service_platform.columns import OPEN_END

from books.types.values import CorporateNumber, RegistrationNo


class InvoiceRegistration(Input):
    registration_no: RegistrationNo
    valid_from: date = Field(strict=False)
    valid_to: date = Field(default=date.fromisoformat(OPEN_END), strict=False)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.valid_from > self.valid_to:
            raise ValueError("取消日は登録日以後にしてください")
        return self


class PartnerFields(Input):
    name: str = Field(min_length=1, max_length=100)
    name_kana: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=200)
    corporate_number: CorporateNumber | None = None
    default_account_code: str | None = None
    # 明細に現れる名前
    aliases: list[str] = Field(default=[], max_length=50)
    invoice_registrations: list[InvoiceRegistration] = Field(default=[], max_length=20)


class PartnerInput(PartnerFields):
    pass


class PartnerPatch(Input):
    """aliases と invoice_registrations は、送った内容で全体を置き換える。"""

    name: str | None = Field(default=None, min_length=1, max_length=100)
    name_kana: str | None = Field(default=None, max_length=100)
    address: str | None = Field(default=None, max_length=200)
    corporate_number: CorporateNumber | None = None
    default_account_code: str | None = None
    aliases: list[str] | None = Field(default=None, max_length=50)
    invoice_registrations: list[InvoiceRegistration] | None = Field(default=None, max_length=20)
    is_active: bool | None = None


class Partner(PartnerFields):
    id: str
    is_active: bool


class PartnerList(Output):
    items: list[Partner]
