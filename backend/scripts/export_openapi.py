"""Export the OpenAPI document of the API to docs/model2/openapi.json.

Usage (from ``backend/``)::

    python -m scripts.export_openapi           # write the snapshot
    python -m scripts.export_openapi --check   # exit 1 if the snapshot is stale

The snapshot always includes the Model 2 debug endpoint, whatever
ENABLE_MODEL2_DEBUG_ENDPOINT says, so it does not depend on who exports it.

No database connection is needed. The output depends on the installed
FastAPI/Pydantic versions, so regenerate the snapshot with the versions from
requirements.txt that the team currently uses.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import create_app

DEFAULT_OUTPUT = Path(__file__).resolve().parents[2] / "docs" / "model2" / "openapi.json"


def render() -> str:
    app = create_app(model2_debug_endpoint=True)
    return json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--check", action="store_true", help="Compare instead of writing.")
    args = parser.parse_args()

    document = render()
    if args.check:
        current = args.output.read_text(encoding="utf-8") if args.output.exists() else ""
        if current != document:
            print(f"{args.output} is stale; run python -m scripts.export_openapi")
            return 1
        print(f"{args.output} is up to date")
        return 0

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(document, encoding="utf-8")
    print(f"OpenAPI written to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
