"""Write the case API's OpenAPI document, from which the console's client is generated.

    python tools/export_openapi.py            # then: cd frontend && pnpm gen:api
"""
from __future__ import annotations

import json
from pathlib import Path

from case_manager.api import app

TARGET = Path(__file__).resolve().parents[1] / "frontend/packages/api-client/case-api.json"


def main() -> None:
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
