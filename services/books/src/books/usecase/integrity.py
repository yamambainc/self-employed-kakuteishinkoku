"""1 つの制約で守れない整合の検査。"""

from collections.abc import Callable

from sqlalchemy import Connection, text

# 誤りの名前と、当てはまる行を数える SQL
CHECKS = {
    "unbalanced_entry": (
        "SELECT count(*) FROM (SELECT entry_id FROM posted_line GROUP BY entry_id "
        "HAVING sum(signed_amount) <> 0 OR count(*) < 2)"
    ),
    "unfinished_entry": "SELECT count(*) FROM journal_entry WHERE state = 'BUILDING'",
    "broken_reference": "SELECT count(*) FROM pragma_foreign_key_check",
    "reversed_entry_posting": (
        "SELECT count(*) FROM transaction_posting p JOIN journal_entry r "
        "ON r.reverses_entry_id = p.journal_entry_id WHERE p.released_at IS NULL"
    ),
    "posting_amount_mismatch": (
        "SELECT count(*) FROM transaction_posting p "
        'JOIN "transaction" t ON t.id = p.transaction_id OR t.merged_into_id = p.transaction_id '
        "JOIN transaction_link k ON k.transaction_id = t.id AND k.unlinked_at IS NULL "
        "JOIN source_line s ON s.id = k.source_line_id "
        "JOIN import_source i ON i.id = s.source_id AND i.nature = 'LEDGER' "
        "WHERE p.released_at IS NULL "
        "AND (SELECT coalesce(sum(signed_amount), 0) FROM posted_line x "
        "WHERE x.entry_id = p.journal_entry_id AND x.account_code = i.ledger_account_code) "
        "<> CASE s.direction WHEN 'IN' THEN s.amount ELSE -s.amount END"
    ),
}


def check(connection: Connection) -> dict[str, int]:
    """誤りの名前と件数。誤りが無ければ空。"""
    found = {name: connection.execute(text(sql)).scalar_one() for name, sql in CHECKS.items()}
    return {name: count for name, count in found.items() if count}


def missing_files(connection: Connection, keys: Callable[[], set[str]]) -> int:
    """保管場所にファイルが無い証憑の数。"""
    wanted = set(connection.execute(text("SELECT object_key FROM document")).scalars())
    return len(wanted - keys()) if wanted else 0
