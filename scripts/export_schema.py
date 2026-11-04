"""pydantic 모델에서 JSON Schema를 만들어 docs/schema/에 저장합니다.

사용 예:
    uv run python scripts/export_schema.py
"""

from __future__ import annotations

import json
from pathlib import Path

from oreum import schema

OUT = Path(__file__).resolve().parent.parent / "docs" / "schema"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name in schema.__all__:
        model = getattr(schema, name)
        path = OUT / f"{name}.json"
        path.write_text(
            json.dumps(model.model_json_schema(), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        print(f"{path.relative_to(OUT.parent.parent)}")


if __name__ == "__main__":
    main()
