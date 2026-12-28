"""サービスの中の、パッケージの依存の向きを確かめる。

決まりは docs/design/system/README.md の「リポジトリの構成」に書く。
"""

import ast
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import cache
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

import pytest

ROOT = Path(__file__).parent
SERVICES = ("books", "filing")

# 上の層から順に並べる。同じ段のパッケージは、互いに使わない
LAYERS = (
    ("起動",),
    ("api",),
    ("usecase",),
    ("store", "adapters", "books_client", "forms", "etax"),
    ("types",),
    ("domain",),
)
RANK = {name: i for i, names in enumerate(LAYERS) for name in names}
# 起動の処理と、コマンド。どの層も使える
ENTRY = {"app", "main", "openapi", "restore", "schemas", "services", "settings"}

# 層ごとの、使えない外のもの
FORBIDDEN = {
    "api": {"sqlalchemy"},
    "usecase": {"sqlalchemy", "fastapi", "starlette"},
    "adapters": {"sqlalchemy", "fastapi", "starlette"},
    "books_client": {"sqlalchemy", "fastapi", "starlette"},
    "forms": {"sqlalchemy", "fastapi", "starlette"},
    "etax": {"sqlalchemy", "fastapi", "starlette"},
    "store": {"fastapi", "starlette"},
    "types": {"sqlalchemy", "fastapi", "starlette"},
    # 入力と結果だけで決まる関数にするため
    "domain": {
        "sqlalchemy",
        "fastapi",
        "starlette",
        "pydantic",
        "service_platform",
        "sqlite3",
        "pathlib",
        "os",
        "io",
        "time",
        "logging",
        "random",
        "uuid",
    },
}

# 理由があって残す例外。api/deps.py は、要求ごとの道具を用意するところ
ALLOWED = {
    # 起動の処理が作った道具を、要求から取り出す
    ("api/deps.py", "services"),
    # Idempotency-Key のテーブルを、登録と変更の受付に渡す
    ("api/deps.py", "store.schema"),
    # 変更の履歴のテーブルを、操作に渡すものに入れる
    ("usecase/context.py", "store.schema"),
}

# まだ層に分けていないファイル。直したら消す。増やさない
PENDING: dict[str, set[str]] = {
    "books": {
        "usecase/apportionment.py",
        "usecase/asset_candidates.py",
        "usecase/balances.py",
        "usecase/closing.py",
        "usecase/closing_content.py",
        "usecase/confirmations.py",
        "usecase/consumption_tax.py",
        "usecase/details.py",
        "usecase/documents.py",
        "usecase/imports.py",
        "usecase/integrity.py",
        "usecase/ledger_files.py",
        "usecase/ledgers.py",
        "usecase/receivables.py",
        "usecase/reports.py",
        "usecase/screening.py",
        "usecase/settlements.py",
        "usecase/sources.py",
        "usecase/suggestions.py",
        "usecase/transactions.py",
    },
    "filing": {
        "api/finalization.py",
        "usecase/calculation.py",
        "usecase/closings.py",
        "usecase/confirmations.py",
        "usecase/documents.py",
        "usecase/etax.py",
        "usecase/finalization.py",
        "usecase/inputs.py",
        "usecase/integrity.py",
        "usecase/losses.py",
        "usecase/reports.py",
        "usecase/year_settings.py",
        "usecase/years.py",
    },
}

# 型などを移した後も、前の場所から使えるようにしている名前。使う側を直したら消す
REEXPORTED: dict[str, set[str]] = {
    "books": {
        "usecase.adjustments.AdjustmentPlan",
        "usecase.adjustments.ApplyInput",
        "usecase.adjustments.CalculationProblem",
        "usecase.adjustments.PlannedEntry",
        "usecase.adjustments.PlannedLine",
        "usecase.adjustments.Status",
        "usecase.assets.ratio_at_disposal",
        "usecase.assets.results",
        "usecase.journal.AdjustmentType",
        "usecase.masters.ReadOnlyRole",
        "usecase.masters.role_account",
        "usecase.values.MAX_AMOUNT",
        "usecase.years.FiscalYear",
        "usecase.years.Settings",
    },
    "filing": set(),
}


@dataclass
class Module:
    path: str
    # サービスの中のモジュール。「store.schema」のように書く
    own: set[str] = field(default_factory=set)
    # 外のパッケージの、先頭の名前
    outside: set[str] = field(default_factory=set)
    # 外のモジュールの、全部の名前
    outside_modules: set[str] = field(default_factory=set)
    # 関数の中か、型の検査のときだけの import
    hidden: list[str] = field(default_factory=list)
    reexported: set[str] = field(default_factory=set)

    @property
    def layer(self) -> str:
        top = self.path.split("/")[0].removesuffix(".py")
        return "起動" if top in ENTRY else top

    @property
    def name(self) -> str:
        return self.path.removesuffix(".py").removesuffix("/__init__").replace("/", ".")


def _source(service: str) -> Path:
    return ROOT / service / "src" / service


def _resolve(service: str, module: str, name: str) -> str:
    """import が指すモジュール。名前がモジュールでなければ、その定義のある所とする。"""
    inner = module.removeprefix(service).removeprefix(".")
    path = _source(service) / inner.replace(".", "/") / name
    if path.with_suffix(".py").exists() or path.is_dir():
        return f"{inner}.{name}".removeprefix(".")
    return inner


def _read(service: str, path: Path) -> Module:
    found = Module(path.relative_to(_source(service)).as_posix())
    tree = ast.parse(path.read_text())
    top = set(tree.body)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for name in (a.name for a in node.names):
                if name.split(".")[0] == service:
                    found.own.add(name.removeprefix(service).removeprefix("."))
                else:
                    found.outside.add(name.split(".")[0])
                    found.outside_modules.add(name)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module.split(".")[0] == service:
                found.own |= {_resolve(service, module, a.name) for a in node.names}
                found.reexported |= {
                    f"{found.name}.{a.name}" for a in node.names if a.asname == a.name
                }
            else:
                found.outside.add(module.split(".")[0])
                found.outside_modules.add(module)
        else:
            continue
        if node not in top:
            found.hidden.append(ast.unparse(node))
    found.own.discard(found.name)
    return found


@cache
def _modules(service: str) -> tuple[Module, ...]:
    source = _source(service)
    paths = (p for p in sorted(source.rglob("*.py")) if "migrations" not in p.parts)
    return tuple(_read(service, p) for p in paths if p != source / "__init__.py")


def _problems(module: Module) -> Iterator[str]:
    layer = module.layer
    for name in sorted(module.own):
        if (module.path, name) in ALLOWED:
            continue
        head = name.split(".")[0]
        target = "起動" if head in ENTRY else head
        if RANK[target] < RANK[layer]:
            yield f"上の層の {name} を使っています"
        elif RANK[target] == RANK[layer] and target != layer:
            yield f"同じ段の {name} を使っています"
        elif layer == "api" and RANK[target] == RANK["store"]:
            yield f"{name} は、usecase を通して使ってください"
        elif layer == "usecase" and name == "store.schema":
            yield "テーブルは、store の関数を通して使ってください"
    if layer == "store" and "service_platform.problems" in module.outside_modules:
        yield "利用者向けのエラーは、usecase で出してください"
    for name in sorted(module.outside & FORBIDDEN.get(layer, set())):
        yield f"{name} は、この層では使えません"
    for statement in module.hidden:
        yield f"import は、ファイルの先頭に書いてください（{statement}）"


@pytest.mark.parametrize("service", SERVICES)
def test_dependencies_go_down(service: str) -> None:
    found = {m.path: problems for m in _modules(service) if (problems := list(_problems(m)))}
    unexpected = {k: v for k, v in found.items() if k not in PENDING[service]}
    assert unexpected == {}
    done = PENDING[service] - found.keys()
    assert done == set(), "層に分けたファイルは、PENDING から消してください"


@pytest.mark.parametrize("service", SERVICES)
def test_modules_have_no_cycle(service: str) -> None:
    modules = _modules(service)
    # パッケージの __init__ は、中身をまとめて見せるだけなので、中のモジュールの側だけを見る
    graph = {m.name: m.own for m in modules if not m.path.endswith("__init__.py")}
    try:
        TopologicalSorter(graph).prepare()
    except CycleError as error:
        pytest.fail(f"循環しています: {' → '.join(error.args[1])}")


@pytest.mark.parametrize("service", SERVICES)
def test_old_places_are_temporary(service: str) -> None:
    """`from a import X as X` は、前の場所から使えるようにしているもの。"""
    found = {name for m in _modules(service) for name in m.reexported}
    assert found == REEXPORTED[service]


def test_services_do_not_import_each_other() -> None:
    for service, other in (SERVICES, SERVICES[::-1]):
        assert [m.path for m in _modules(service) if other in m.outside] == []
