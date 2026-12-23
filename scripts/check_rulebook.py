"""Check the Listening Rule Book in docs/rulebook/ (L-03).

Fails if a rule ID is defined twice, is defined in the wrong file, is referenced but never
defined, or if a question type (MASTER_CONTEXT §4) has no subsection in generation.md.

Usage:
    uv run python scripts/check_rulebook.py [RULEBOOK_DIR]
"""

import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from listening_core.schemas.question_bank import LISTENING_TYPES

DEFAULT_DIR = Path(__file__).resolve().parents[1] / "docs" / "rulebook"

# Which file may define which rule prefix.
FILE_PREFIX = {
    "structure.md": "STR",
    "generation.md": "GEN",
    "grading.md": "GRD",
}
RULE_ID = re.compile(r"\bR-(?:STR|GEN|GRD)-\d+\b")
# A definition is a bullet that starts with the bold ID: "- **R-GEN-12** ..."
DEFINITION = re.compile(r"^\s*[-*]\s+\*\*(R-(STR|GEN|GRD)-\d+)\*\*")
TYPE_HEADING = re.compile(r"^#{2,6}\s+`?([a-z_]+)`?\s*$")


@dataclass(frozen=True)
class Definition:
    rule_id: str
    prefix: str
    file: str
    line: int


def parse_definitions(name: str, text: str) -> list[Definition]:
    found: list[Definition] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        match = DEFINITION.match(line)
        if match:
            found.append(Definition(match.group(1), match.group(2), name, lineno))
    return found


def find_references(name: str, text: str) -> list[tuple[str, str, int]]:
    """Every rule ID mentioned outside its own definition, as (id, file, line)."""
    refs: list[tuple[str, str, int]] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        match = DEFINITION.match(line)
        rest = line[match.end() :] if match else line
        refs.extend((rule_id, name, lineno) for rule_id in RULE_ID.findall(rest))
    return refs


def type_headings(text: str) -> set[str]:
    return {m.group(1) for line in text.splitlines() if (m := TYPE_HEADING.match(line))}


def check(files: dict[str, str], question_types: Iterable[str]) -> list[str]:
    """Return a list of error messages; empty means the Rule Book is consistent."""
    errors: list[str] = []
    for name in FILE_PREFIX:
        if name not in files:
            errors.append(f"missing file: {name}")

    definitions = [d for name, text in sorted(files.items()) for d in parse_definitions(name, text)]
    seen: dict[str, Definition] = {}
    for d in definitions:
        if d.rule_id in seen:
            first = seen[d.rule_id]
            errors.append(
                f"{d.file}:{d.line}: duplicate rule ID {d.rule_id} "
                f"(first defined at {first.file}:{first.line})"
            )
        else:
            seen[d.rule_id] = d
        expected = FILE_PREFIX.get(d.file)
        if expected != d.prefix:
            where = f"only in {_file_for(d.prefix)}"
            errors.append(f"{d.file}:{d.line}: {d.rule_id} must be defined {where}")

    for name, text in sorted(files.items()):
        for rule_id, file, line in find_references(name, text):
            if rule_id not in seen:
                errors.append(f"{file}:{line}: reference to undefined rule {rule_id}")

    headings = type_headings(files.get("generation.md", ""))
    for question_type in question_types:
        if question_type not in headings:
            errors.append(f"generation.md: no '### {question_type}' subsection")
    return errors


def _file_for(prefix: str) -> str:
    return next(name for name, p in FILE_PREFIX.items() if p == prefix)


def load(directory: Path) -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(directory.glob("*.md"))}


def main(argv: list[str]) -> int:
    directory = Path(argv[1]) if len(argv) > 1 else DEFAULT_DIR
    files = load(directory)
    errors = check(files, sorted(t.value for t in LISTENING_TYPES))
    for error in errors:
        print(error)
    if errors:
        print(f"Rule Book check failed: {len(errors)} problem(s)")
        return 1
    count = sum(len(parse_definitions(n, t)) for n, t in files.items())
    print(f"Rule Book OK: {count} rules in {len(files)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
