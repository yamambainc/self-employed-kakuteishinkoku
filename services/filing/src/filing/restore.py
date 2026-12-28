"""申告のバックアップの検査と復元。"""

import sys

from service_platform.restore import run

from filing.services import MIGRATIONS, Services
from filing.settings import Settings


def main(arguments: list[str]) -> int:
    return run(arguments, lambda: Services.create(Settings.from_env()), MIGRATIONS)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
