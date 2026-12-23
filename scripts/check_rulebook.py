"""Check the Listening or Reading Rule Book.

Validate rule definitions, references and generation headings.

Usage:
    uv run python scripts/check_rulebook.py [--reading] [RULEBOOK_DIR]
"""

import argparse
import re
import sys
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from listening_core.schemas.question_bank import QuestionType

DEFAULT_DIR = Path(__file__).resolve().parents[1] / "docs" / "rulebook"

# Reading types from MASTER_CONTEXT_READING §R2, independent of the schema rollout.
READING_ONLY_TYPES = (
    "true_false_not_given",
    "yes_no_not_given",
    "matching_headings",
    "matching_information",
    "matching_features",
    "matching_sentence_endings",
    "summary_completion_bank",
    "diagram_label_completion",
)
READING_TYPES = (
    "mcq_single",
    "mcq_multi",
    "sentence_completion",
    "summary_completion",
    "note_completion",
    "table_completion",
    "flow_chart_completion",
    "short_answer",
    *READING_ONLY_TYPES,
)
LISTENING_TYPES = tuple(t.value for t in QuestionType if t.value not in READING_ONLY_TYPES)

# Which file may define which rule prefix.
FILE_PREFIX = {
    "structure.md": "STR",
    "generation.md": "GEN",
    "grading.md": "GRD",
}
RULE_ID = re.compile(r"\bRD?-(?:STR|GEN|GRD)-\d+\b")
# A definition is a bullet that starts with the bold ID: "- **RD-GEN-12** ..."
DEFINITION = re.compile(r"^\s*[-*]\s+\*\*(RD?-(STR|GEN|GRD)-\d+)\*\*")
TYPE_HEADING = re.compile(r"^#{2,6}\s+`?([a-z_]+)`?\s*$")
READING_TYPE_HEADING = re.compile(r"^##\s+`([a-z_]+)`\s*$")


@dataclass(frozen=True)
class Definition:
    rule_id: str
    prefix: str
    file: str
    line: int


def parse_definitions(name: str, text: str, *, namespace: str = "R") -> list[Definition]:
    found: list[Definition] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        match = DEFINITION.match(line)
        if match and match.group(1).startswith(f"{namespace}-"):
            found.append(Definition(match.group(1), match.group(2), name, lineno))
    return found


def find_references(name: str, text: str, *, namespace: str = "R") -> list[tuple[str, str, int]]:
    """Every rule ID mentioned outside its own definition, as (id, file, line)."""
    refs: list[tuple[str, str, int]] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        match = DEFINITION.match(line)
        rest = line[match.end() :] if match else line
        refs.extend(
            (rule_id, name, lineno)
            for rule_id in RULE_ID.findall(rest)
            if rule_id.startswith(f"{namespace}-")
        )
    return refs


def type_headings(text: str) -> set[str]:
    return {m.group(1) for line in text.splitlines() if (m := TYPE_HEADING.match(line))}


def check(
    files: dict[str, str], question_types: Iterable[str], *, reading: bool = False
) -> list[str]:
    """Return a list of error messages; empty means the Rule Book is consistent."""
    errors: list[str] = []
    namespace = "RD" if reading else "R"
    for name in FILE_PREFIX:
        if name not in files:
            errors.append(f"missing file: {name}")

    definitions = [
        d
        for name, text in sorted(files.items())
        for d in parse_definitions(name, text, namespace=namespace)
    ]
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
        for rule_id, file, line in find_references(name, text, namespace=namespace):
            if rule_id not in seen:
                errors.append(f"{file}:{line}: reference to undefined rule {rule_id}")

    generation = files.get("generation.md", "")
    if reading:
        errors.extend(check_reading_headings(generation, question_types))
    else:
        headings = type_headings(generation)
        for question_type in question_types:
            if question_type not in headings:
                errors.append(f"generation.md: no '### {question_type}' subsection")
    return errors


def check_reading_headings(generation: str, question_types: Iterable[str]) -> list[str]:
    headings = Counter(
        m.group(1) for line in generation.splitlines() if (m := READING_TYPE_HEADING.match(line))
    )
    expected = tuple(question_types)
    errors: list[str] = []
    for question_type in expected:
        count = headings[question_type]
        if count == 0:
            errors.append(f"generation.md: no '## `{question_type}`' subsection")
        elif count > 1:
            errors.append(f"generation.md: duplicate {question_type} subsection")
    for question_type in sorted(headings.keys() - set(expected)):
        errors.append(f"generation.md: unknown question type {question_type}")
    return errors


def _file_for(prefix: str) -> str:
    return next(name for name, p in FILE_PREFIX.items() if p == prefix)


def load(directory: Path) -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in sorted(directory.glob("*.md"))}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path)
    parser.add_argument("--reading", action="store_true", help="Check a Reading Rule Book.")
    args = parser.parse_args(argv[1:])
    directory = args.directory or (DEFAULT_DIR / "reading" if args.reading else DEFAULT_DIR)
    reading = args.reading or directory.resolve().name == "reading"
    namespace = "RD" if reading else "R"
    files = load(directory)
    errors = check(files, READING_TYPES if reading else LISTENING_TYPES, reading=reading)
    for error in errors:
        print(error)
    if errors:
        print(f"Rule Book check failed: {len(errors)} problem(s)")
        return 1
    count = sum(len(parse_definitions(n, t, namespace=namespace)) for n, t in files.items())
    print(f"Rule Book OK: {count} rules in {len(files)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
