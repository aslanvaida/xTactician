"""``features/`` must stay pure: no I/O, no clocks, no brokers or stores."""

import ast
from pathlib import Path

FORBIDDEN = {
    "os", "io", "pathlib", "json", "time", "socket", "random", "datetime", "logging",
    "redis", "confluent_kafka", "psycopg", "sqlalchemy", "httpx", "requests", "anthropic",
    "xtactician.stores", "xtactician.stream", "xtactician.replay", "xtactician.api",
}  # fmt: skip


def test_features_package_imports_nothing_impure() -> None:
    root = Path("src/xtactician/features")
    for path in sorted(root.glob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module == "datetime" and {a.name for a in node.names} <= {"date"}:
                    continue  # the `date` value type is pure; clocks (datetime.now) are not
                names = [node.module]
            for name in names:
                hit = {f for f in FORBIDDEN if name == f or name.startswith(f + ".")}
                assert not hit, f"{path.name} imports {name}"
