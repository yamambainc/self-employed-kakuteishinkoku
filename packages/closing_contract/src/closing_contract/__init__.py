"""決算スナップショットの契約。作る books と、受け取るサービスが使う。"""

from closing_contract.codec import UnsupportedVersionError, decode, digest, encode
from closing_contract.model import VERSION, ClosingContent
from closing_contract.report_lines import (
    EXTRA_LIMITS,
    EXTRA_NAME_LENGTH,
    REPORT_LINES,
    Category,
    ReportLine,
    ReturnType,
    destination,
)
from closing_contract.simplified_tax import simplified_tax_notices
from closing_contract.verify import find_final_problems, find_problems

__all__ = [
    "EXTRA_LIMITS",
    "EXTRA_NAME_LENGTH",
    "REPORT_LINES",
    "VERSION",
    "Category",
    "ClosingContent",
    "ReportLine",
    "ReturnType",
    "UnsupportedVersionError",
    "decode",
    "destination",
    "digest",
    "encode",
    "find_final_problems",
    "find_problems",
    "simplified_tax_notices",
]
