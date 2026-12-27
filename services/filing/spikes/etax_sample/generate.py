"""試験用の .xtx を作り、検査に通ったものだけを書き出す。"""

from __future__ import annotations

import os
import re
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import sample

from filing.etax import cross_checks
from filing.etax.builder import Submission, build
from filing.etax.schema import validate


def amounts(submission: Submission) -> dict[tuple[str, str], int]:
    return {
        (form.form_id, tag): value
        for form in submission.forms
        for tag, value in form.values.items()
        if isinstance(value, int)
    }


def main(schema_root: Path, output: Path) -> None:
    user_id = os.environ.get("ETAX_USER_ID", "")
    if not re.fullmatch(r"(\d{16})?", user_id):
        raise SystemExit("ETAX_USER_ID は 16 桁の数字にする")
    today = datetime.now(ZoneInfo("Asia/Tokyo")).date()
    jobs = (
        ("shotoku-r8-sample.xtx", sample.income_tax, "RKO0010-260.xsd", cross_checks.INCOME_TAX),
        (
            "shohi-r8-sample.xtx",
            sample.consumption_tax,
            "RSH0010-261.xsd",
            cross_checks.CONSUMPTION_TAX_SPECIAL,
        ),
    )
    documents = {}
    for file_name, make, schema_file, pairs in jobs:
        submission = make(user_id, today)
        if problems := cross_checks.find_mismatches(amounts(submission), pairs):
            raise SystemExit("\n".join(problems))
        document = build(submission, schema_root)
        validate(schema_root, submission.namespace, schema_file, document)
        documents[file_name] = document
    output.mkdir(parents=True, exist_ok=True)
    for file_name, document in documents.items():
        (output / file_name).write_bytes(document)
        print(output / file_name)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
