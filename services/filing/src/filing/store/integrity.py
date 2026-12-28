"""1 つの制約で守れない整合の検査。"""

import hashlib
from collections.abc import Callable

from sqlalchemy import Connection, select, text

from filing.store import schema

# 誤りの名前と、当てはまる行を数える SQL
CHECKS = {
    "broken_reference": "SELECT count(*) FROM pragma_foreign_key_check",
    "finalized_without_run": (
        "SELECT count(*) FROM filing_year y WHERE y.state = 'FINALIZED' AND ("
        "SELECT e.kind FROM filing_year_event e WHERE e.year = y.year "
        "ORDER BY e.occurred_at DESC, e.id DESC LIMIT 1) IS NOT 'FINALIZE'"
    ),
    "overused_loss": (
        "SELECT count(*) FROM loss_carryover l WHERE l.amount < (SELECT "
        "coalesce(sum(u.amount), 0) FROM loss_carryover_usage u "
        "WHERE u.loss_carryover_id = l.id AND u.voided_at IS NULL)"
    ),
}

_KEPT = (
    "SELECT object_key FROM document d WHERE NOT EXISTS (SELECT 1 FROM document_file_loss x "
    "WHERE x.document_id = d.id AND x.found_at IS NULL)"
)


def check(connection: Connection) -> dict[str, int]:
    """誤りの名前と件数。誤りが無ければ空。"""
    found = {name: connection.execute(text(sql)).scalar_one() for name, sql in CHECKS.items()}
    i = schema.closing_import
    found["closing_hash_mismatch"] = sum(
        hashlib.sha256(row.content).hexdigest() != row.content_sha256
        for row in connection.execute(select(i.c.content, i.c.content_sha256))
    )
    return {name: count for name, count in found.items() if count}


def missing_files(connection: Connection, keys: Callable[[], set[str]]) -> int:
    """保管場所にファイルが無い証憑の数。元のファイルも無いと確かめたものを除く。"""
    wanted = set(connection.execute(text(_KEPT)).scalars())
    return len(wanted - keys()) if wanted else 0
