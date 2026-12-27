"""Export JSON Schema for every top-level shared model into docs/schemas/ (`make schema`).

Usage:
    uv run python scripts/export_schemas.py           # write docs/schemas/*.json
    uv run python scripts/export_schemas.py --check   # exit 1 if the committed files are stale
"""

import argparse
import json
import sys
from pathlib import Path

from pydantic import BaseModel

from listening_core.schemas.answers import ChoiceAnswer, TextAnswer
from listening_core.schemas.feedback import Explanation
from listening_core.schemas.grading import GradeResult
from listening_core.schemas.question_bank import (
    GroupPublic,
    Question,
    QuestionGroup,
    QuestionPublic,
    SectionContent,
    TestContent,
)
from listening_core.schemas.reading import (
    Passage,
    PassagePublic,
    ReadingExplanation,
    ReadingSectionContent,
    ReadingTestContent,
)
from listening_core.schemas.transcript import Transcript

MODELS: tuple[type[BaseModel], ...] = (
    TestContent,
    SectionContent,
    QuestionGroup,
    Question,
    GroupPublic,
    QuestionPublic,
    TextAnswer,
    ChoiceAnswer,
    GradeResult,
    Transcript,
    Explanation,
    ReadingTestContent,
    ReadingSectionContent,
    Passage,
    PassagePublic,
    ReadingExplanation,
)

OUT_DIR = Path(__file__).resolve().parents[1] / "docs" / "schemas"


def render(model: type[BaseModel]) -> str:
    """Deterministic JSON Schema text for one model (sorted keys, trailing newline)."""
    return (
        json.dumps(model.model_json_schema(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    )


def expected_files() -> dict[str, str]:
    return {f"{model.__name__}.json": render(model) for model in MODELS}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if docs/schemas is stale")
    args = parser.parse_args()

    files = expected_files()
    if args.check:
        stale = sorted(
            name
            for name, text in files.items()
            if not (OUT_DIR / name).is_file() or (OUT_DIR / name).read_text() != text
        )
        extra = sorted(p.name for p in OUT_DIR.glob("*.json") if p.name not in files)
        if stale or extra:
            print(f"docs/schemas is stale. Run `make schema`. stale={stale} extra={extra}")
            return 1
        print(f"docs/schemas is up to date ({len(files)} files)")
        return 0

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (OUT_DIR / name).write_text(text)
    print(f"wrote {len(files)} schemas to {OUT_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
