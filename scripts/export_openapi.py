"""Write the API's OpenAPI document to frontend/src/api/openapi.json.

The frontend's TypeScript types are generated from that file, and a backend
test fails when it falls behind the API. Run via `make openapi`.
"""

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))

from ledger.api.app import create_app  # noqa: E402

TARGET = ROOT / "frontend" / "src" / "api" / "openapi.json"


def main() -> None:
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(json.dumps(create_app().openapi(), indent=2, sort_keys=True) + "\n")
    print(f"wrote {TARGET.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
