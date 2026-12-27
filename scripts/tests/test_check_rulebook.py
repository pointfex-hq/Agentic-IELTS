"""Tests for the Listening and Reading Rule Book checker."""

from pathlib import Path

import pytest

import check_rulebook
from listening_core.schemas.question_bank import LISTENING_TYPES, READING_TYPES

ALL_TYPES = sorted(t.value for t in LISTENING_TYPES)


def minimal_files(**overrides: str) -> dict[str, str]:
    generation = "\n".join(f"### {t}\n- **R-GEN-{i:02d}** rule." for i, t in enumerate(ALL_TYPES))
    files = {
        "README.md": "See R-STR-01 and R-GRD-01.",
        "structure.md": "- **R-STR-01** A test has 40 questions (R-GRD-01).",
        "generation.md": generation,
        "grading.md": "- **R-GRD-01** One mark per question.",
    }
    files.update(overrides)
    return files


def test_check_rulebook_real_docs_pass() -> None:
    files = check_rulebook.load(check_rulebook.DEFAULT_DIR)
    assert check_rulebook.check(files, ALL_TYPES) == []


def test_check_rulebook_real_docs_have_rules_in_every_file() -> None:
    files = check_rulebook.load(check_rulebook.DEFAULT_DIR)
    for name in check_rulebook.FILE_PREFIX:
        assert check_rulebook.parse_definitions(name, files[name]), name


def test_check_rulebook_minimal_valid_passes() -> None:
    assert check_rulebook.check(minimal_files(), ALL_TYPES) == []


def test_check_rulebook_duplicate_id_fails() -> None:
    files = minimal_files()
    files["grading.md"] = "- **R-GRD-01** One mark.\n- **R-GRD-01** Again."
    errors = check_rulebook.check(files, ALL_TYPES)
    assert any("duplicate rule ID R-GRD-01" in e for e in errors)


def test_check_rulebook_id_in_wrong_file_fails() -> None:
    files = minimal_files()
    files["structure.md"] += "\n- **R-GRD-02** Misplaced."
    errors = check_rulebook.check(files, ALL_TYPES)
    assert any("R-GRD-02 must be defined only in grading.md" in e for e in errors)


def test_check_rulebook_definition_in_readme_fails() -> None:
    files = minimal_files()
    files["README.md"] += "\n- **R-STR-09** Not allowed here."
    errors = check_rulebook.check(files, ALL_TYPES)
    assert any("README.md" in e and "R-STR-09" in e for e in errors)


@pytest.mark.parametrize("file", ["README.md", "grading.md"])
def test_check_rulebook_undefined_reference_fails(file: str) -> None:
    files = minimal_files()
    files[file] += "\nAs required by R-GEN-999."
    errors = check_rulebook.check(files, ALL_TYPES)
    assert any(f"{file}:" in e and "undefined rule R-GEN-999" in e for e in errors)


def test_check_rulebook_reference_inside_definition_is_checked() -> None:
    files = minimal_files()
    files["structure.md"] = "- **R-STR-01** See R-STR-77."
    errors = check_rulebook.check(files, ALL_TYPES)
    assert any("undefined rule R-STR-77" in e for e in errors)


def test_check_rulebook_missing_question_type_fails() -> None:
    files = minimal_files()
    files["generation.md"] = files["generation.md"].replace("### mcq_multi", "### mcq multi")
    errors = check_rulebook.check(files, ALL_TYPES)
    assert errors == ["generation.md: no '### mcq_multi' subsection"]


def test_check_rulebook_missing_file_fails() -> None:
    files = minimal_files()
    del files["grading.md"]
    files["structure.md"] = "- **R-STR-01** Test."
    files["README.md"] = ""
    assert check_rulebook.check(files, ALL_TYPES) == ["missing file: grading.md"]


def test_check_rulebook_main_reports_failure(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for name, text in minimal_files().items():
        (tmp_path / name).write_text(text)
    assert check_rulebook.main(["check_rulebook.py", str(tmp_path)]) == 0
    (tmp_path / "grading.md").write_text("- **R-GRD-01** x\n- **R-GRD-01** y")
    assert check_rulebook.main(["check_rulebook.py", str(tmp_path)]) == 1
    assert "Rule Book check failed" in capsys.readouterr().out


def test_reading_rulebook_real_docs_pass(capsys: pytest.CaptureFixture[str]) -> None:
    directory = check_rulebook.DEFAULT_DIR / "reading"
    assert check_rulebook.main(["check_rulebook.py", str(directory)]) == 0
    assert "Rule Book OK:" in capsys.readouterr().out
    files = check_rulebook.load(directory)
    for name in check_rulebook.FILE_PREFIX:
        assert check_rulebook.parse_definitions(name, files[name], namespace="RD"), name


@pytest.fixture
def reading_files() -> dict[str, str]:
    return check_rulebook.load(check_rulebook.DEFAULT_DIR / "reading")


@pytest.mark.parametrize("incorrect", ["", "### `mcq_multi`", "## mcq_multi"])
def test_reading_rulebook_requires_exact_type_heading(
    reading_files: dict[str, str], incorrect: str
) -> None:
    reading_files["generation.md"] = reading_files["generation.md"].replace(
        "## `mcq_multi`", incorrect
    )
    errors = check_rulebook.check(reading_files, check_rulebook.READING_TYPES, reading=True)
    assert errors == ["generation.md: no '## `mcq_multi`' subsection"]


def test_reading_rulebook_reports_duplicate_id(
    reading_files: dict[str, str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    reading_files["grading.md"] += "\n- **RD-GRD-01** Another rule.\n"
    for name, text in reading_files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    assert check_rulebook.main(["check_rulebook.py", "--reading", str(tmp_path)]) == 1
    assert "duplicate rule ID RD-GRD-01" in capsys.readouterr().out


def test_reading_rulebook_checks_rule_placement_and_references(
    reading_files: dict[str, str],
) -> None:
    reading_files["structure.md"] += "\n- **RD-GRD-99** See RD-GEN-999.\n"
    errors = check_rulebook.check(reading_files, check_rulebook.READING_TYPES, reading=True)
    assert any("RD-GRD-99 must be defined only in grading.md" in error for error in errors)
    assert any("reference to undefined rule RD-GEN-999" in error for error in errors)


def test_reading_types_match_the_schema() -> None:
    # The script keeps its own list on purpose (R-05). This test reports any drift.
    assert len(check_rulebook.READING_TYPES) == 16
    assert set(check_rulebook.READING_TYPES) == {t.value for t in READING_TYPES}
