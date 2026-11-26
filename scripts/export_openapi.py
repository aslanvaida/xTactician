"""Write the FastAPI OpenAPI schema (including SSE payload components) to a JSON file.

Usage: uv run python scripts/export_openapi.py build/openapi.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from xtactician.api.app import create_app


def main() -> None:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "build/openapi.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    schema = create_app().openapi()
    out.write_text(json.dumps(schema, indent=1, sort_keys=True) + "\n")
    n_paths = len(schema.get("paths", {}))
    n_schemas = len(schema.get("components", {}).get("schemas", {}))
    print(f"wrote {out} ({n_paths} paths, {n_schemas} schemas)")


if __name__ == "__main__":
    main()
