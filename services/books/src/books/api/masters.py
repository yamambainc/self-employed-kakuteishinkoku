from typing import Any

from fastapi import APIRouter

from books.api.deps import CommandsDep, IdempotencyKey, ReadContext
from books.types.accounts import (
    Account,
    AccountInput,
    AccountList,
    AccountPatch,
    ReportLineList,
    TaxCategoryList,
)
from books.types.partners import Partner, PartnerInput, PartnerList, PartnerPatch
from books.types.posting_rules import (
    PostingRule,
    PostingRuleInput,
    PostingRuleList,
    PostingRulePatch,
)
from books.types.sources import (
    BalanceConfirmationInput,
    BalanceConfirmationList,
    ImportSource,
    ImportSourceInput,
    ImportSourceList,
    ImportSourcePatch,
)
from books.usecase import accounts, imports, partners, posting_rules, sources

router = APIRouter(tags=["マスタ"])


@router.get("/report-lines", operation_id="listReportLines", summary="決算書の行の一覧")
def report_lines() -> ReportLineList:
    return accounts.list_report_lines()


@router.get("/tax-categories", operation_id="listTaxCategories", summary="税区分の一覧")
def tax_categories(ctx: ReadContext) -> TaxCategoryList:
    return accounts.list_tax_categories(ctx)


@router.get("/accounts", operation_id="listAccounts", summary="勘定科目の一覧")
def list_accounts(ctx: ReadContext) -> AccountList:
    return accounts.list_accounts(ctx)


@router.post(
    "/accounts",
    operation_id="createAccount",
    summary="勘定科目の追加",
    status_code=201,
    response_model=Account,
)
def create_account(
    body: AccountInput, commands: CommandsDep, idempotency_key: IdempotencyKey
) -> Any:
    return commands.post(idempotency_key, body, lambda ctx: accounts.create_account(ctx, body))


@router.patch("/accounts/{code}", operation_id="updateAccount", summary="勘定科目の変更")
def update_account(code: str, body: AccountPatch, commands: CommandsDep) -> Account:
    return commands.write(lambda ctx: accounts.update_account(ctx, code, body))


@router.get("/partners", operation_id="listPartners", summary="取引先の一覧")
def list_partners(ctx: ReadContext) -> PartnerList:
    return partners.list_partners(ctx)


@router.post(
    "/partners",
    operation_id="createPartner",
    summary="取引先の追加",
    status_code=201,
    response_model=Partner,
)
def create_partner(
    body: PartnerInput, commands: CommandsDep, idempotency_key: IdempotencyKey
) -> Any:
    return commands.post(idempotency_key, body, lambda ctx: partners.create_partner(ctx, body))


@router.patch("/partners/{partner_id}", operation_id="updatePartner", summary="取引先の変更")
def update_partner(partner_id: str, body: PartnerPatch, commands: CommandsDep) -> Partner:
    return commands.write(lambda ctx: partners.update_partner(ctx, partner_id, body))


@router.get("/posting-rules", operation_id="listPostingRules", summary="仕訳ルールの一覧")
def list_rules(ctx: ReadContext) -> PostingRuleList:
    return posting_rules.list_rules(ctx)


@router.post(
    "/posting-rules",
    operation_id="createPostingRule",
    summary="仕訳ルールの追加",
    status_code=201,
    response_model=PostingRule,
)
def create_rule(
    body: PostingRuleInput, commands: CommandsDep, idempotency_key: IdempotencyKey
) -> Any:
    return commands.post(idempotency_key, body, lambda ctx: posting_rules.create_rule(ctx, body))


@router.patch(
    "/posting-rules/{rule_id}", operation_id="updatePostingRule", summary="仕訳ルールの変更"
)
def update_rule(rule_id: str, body: PostingRulePatch, commands: CommandsDep) -> PostingRule:
    return commands.write(lambda ctx: posting_rules.update_rule(ctx, rule_id, body))


@router.get("/import-sources", operation_id="listImportSources", summary="取込元の一覧")
def list_sources(ctx: ReadContext) -> ImportSourceList:
    return sources.list_sources(ctx)


@router.post(
    "/import-sources",
    operation_id="createImportSource",
    summary="取込元の追加",
    status_code=201,
    response_model=ImportSource,
)
def create_source(
    body: ImportSourceInput, commands: CommandsDep, idempotency_key: IdempotencyKey
) -> Any:
    return commands.post(idempotency_key, body, lambda ctx: sources.create_source(ctx, body))


@router.patch(
    "/import-sources/{source_id}", operation_id="updateImportSource", summary="取込元の変更"
)
def update_source(source_id: str, body: ImportSourcePatch, commands: CommandsDep) -> ImportSource:
    return commands.write(lambda ctx: imports.change_source(ctx, source_id, body))


@router.get(
    "/import-sources/{source_id}/balance-confirmations",
    operation_id="listBalanceConfirmations",
    summary="確かめた残高の一覧",
)
def list_balances(source_id: str, ctx: ReadContext) -> BalanceConfirmationList:
    return sources.list_balances(ctx, source_id)


@router.post(
    "/import-sources/{source_id}/balance-confirmations",
    operation_id="confirmBalance",
    summary="残高の確認",
    status_code=201,
    response_model=BalanceConfirmationList,
)
def confirm_balance(
    source_id: str,
    body: BalanceConfirmationInput,
    commands: CommandsDep,
    idempotency_key: IdempotencyKey,
) -> Any:
    return commands.post(
        idempotency_key, body, lambda ctx: sources.confirm_balance(ctx, source_id, body)
    )
