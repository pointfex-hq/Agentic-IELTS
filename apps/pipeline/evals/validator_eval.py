"""Validator evaluation runner against the real L-15/L-16 pipeline code (L-44)."""

from collections.abc import Mapping, Sequence
from functools import cache
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType
from typing import Any
from uuid import UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from evals.schemas import (
    DefectRecall,
    ValidatorCase,
    ValidatorCaseFailure,
    ValidatorDefectType,
    ValidatorMetrics,
)
from listening_core.llm.client import StructuredLLM
from listening_core.llm.fake import FakeCall, FakeLLMClient
from listening_core.schemas.question_bank import Question, QuestionGroup, is_text_answer
from listening_core.schemas.transcript import Segment, Transcript

DEFAULT_VALIDATOR_DATA = Path(__file__).with_name("data") / "validator_cases.yaml"
_NODES_DIR = Path(__file__).resolve().parents[1] / "nodes"
_NAMESPACE = UUID("8b7f7e0d-42a1-4c2d-9f31-41e4d6c40044")
_DEFECT_TYPES: tuple[ValidatorDefectType, ...] = (
    "wrong_key",
    "ambiguous",
    "leaked_wording",
    "missing_evidence",
)


class EvalKeyedGroup(BaseModel):
    """Minimal ``KeyedGroupLike`` container for ``verify_group`` and ``validate_section``."""

    model_config = ConfigDict(extra="forbid")

    group: QuestionGroup
    validation: dict[UUID, dict[str, Any]] = Field(default_factory=dict)
    prompt_versions: dict[str, int] = Field(default_factory=dict)


@cache
def _load_node(name: str) -> ModuleType:
    spec = spec_from_file_location(f"_eval_node_{name}", _NODES_DIR / f"{name}.py")
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load pipeline node {name!r} from {_NODES_DIR}")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_validator_cases(path: Path = DEFAULT_VALIDATOR_DATA) -> list[ValidatorCase]:
    """Load golden validator cases from JSON-subset YAML 1.2 without external YAML dependencies."""
    return TypeAdapter(list[ValidatorCase]).validate_json(path.read_bytes())


def build_case_inputs(case: ValidatorCase) -> tuple[EvalKeyedGroup, Transcript]:
    """Convert one ``ValidatorCase`` into a real ``EvalKeyedGroup`` and ``Transcript``."""
    audio_id = uuid5(_NAMESPACE, f"audio:{case.id}")
    group_id = uuid5(_NAMESPACE, f"group:{case.id}")
    question_id = uuid5(_NAMESPACE, f"question:{case.id}")

    transcript = Transcript(
        audio_id=audio_id,
        source="script_aligned",
        segments=[
            Segment(
                start_s=turn.start_s,
                end_s=turn.end_s,
                speaker=turn.speaker,
                text=turn.text,
                words=[],
            )
            for turn in case.transcript
        ],
    )
    accepted = (
        list(dict.fromkeys([case.correct_answer, *case.accepted_answers]))
        if is_text_answer(case.question_type)
        else []
    )
    question = Question(
        id=question_id,
        number=1,
        type=case.question_type,
        prompt=case.prompt,
        correct_answer=case.correct_answer,
        accepted_answers=accepted,
        evidence=case.evidence,
        status="draft",
    )
    group = QuestionGroup(
        id=group_id,
        type=case.question_type,
        instructions=case.instructions,
        word_limit=case.word_limit,
        options=case.options,
        n_correct=None,
        image_key=None,
        template=None,
        questions=[question],
    )
    return EvalKeyedGroup(group=group), transcript


def make_fake_solver_client(case: ValidatorCase) -> FakeLLMClient:
    """Deterministic ``FakeLLMClient`` returning ``case.fake_solver`` for ``SolverAnswers``."""

    def respond(_call: FakeCall) -> dict[str, Any]:
        hint = case.fake_solver
        return {
            "answers": [
                {
                    "number": 1,
                    "answer": hint.answer,
                    "confidence": hint.confidence,
                    "ambiguous": hint.ambiguous,
                    "ambiguity_reason": hint.ambiguity_reason,
                }
            ]
        }

    return FakeLLMClient({"SolverAnswers": respond})


def evaluate_validator(
    cases: Sequence[ValidatorCase],
    *,
    llm: StructuredLLM | None = None,
    model: str = "fake-validator",
) -> ValidatorMetrics:
    """Evaluate the real L-15/L-16 validator across ``cases``.

    When ``llm`` is ``None``, runs in deterministic ``--fake`` mode using each case's
    ``fake_solver`` stub. When ``llm`` is provided, calls it for every case (live mode).
    """
    verify_evidence = _load_node("verify_evidence")
    validate_solver = _load_node("validate_solver")

    tp = fp = tn = fn = 0
    defect_totals: dict[ValidatorDefectType, int] = dict.fromkeys(_DEFECT_TYPES, 0)
    defect_caught: dict[ValidatorDefectType, int] = dict.fromkeys(_DEFECT_TYPES, 0)
    failures: list[ValidatorCaseFailure] = []
    prompt_version = "solver.v1"

    for case in cases:
        keyed, transcript = build_case_inputs(case)
        verified = verify_evidence.verify_group(keyed, transcript)
        case_llm: StructuredLLM = llm if llm is not None else make_fake_solver_client(case)
        updated_groups, section_result = validate_solver.validate_section(
            case_llm, [verified], transcript, model=model
        )
        if section_result.prompt_version:
            name, ver = next(iter(section_result.prompt_version.items()))
            prompt_version = f"{name}.v{ver}"

        actual_rejected = not section_result.passed
        expected_rejected = case.label == "bad"
        reject_codes = _extract_reject_codes(updated_groups[0].validation)

        if case.defect_type is not None:
            defect_totals[case.defect_type] += 1
            if actual_rejected:
                defect_caught[case.defect_type] += 1

        if expected_rejected and actual_rejected:
            tp += 1
        elif expected_rejected and not actual_rejected:
            fn += 1
            failures.append(
                ValidatorCaseFailure(
                    case_id=case.id,
                    label=case.label,
                    defect_type=case.defect_type,
                    expected_rejected=True,
                    actual_rejected=False,
                    reject_codes=reject_codes,
                    detail=f"Missed {case.defect_type} defect: {case.note}",
                )
            )
        elif not expected_rejected and actual_rejected:
            fp += 1
            reasons_text = "; ".join(section_result.feedback) or ", ".join(reject_codes)
            failures.append(
                ValidatorCaseFailure(
                    case_id=case.id,
                    label=case.label,
                    defect_type=None,
                    expected_rejected=False,
                    actual_rejected=True,
                    reject_codes=reject_codes,
                    detail=f"False reject on good question: {reasons_text}",
                )
            )
        else:
            tn += 1

    good_count = tn + fp
    bad_count = tp + fn
    precision = _rate(tp, tp + fp) if (tp + fp) else 1.0
    recall = _rate(tp, bad_count) if bad_count else 1.0
    false_reject_rate = _rate(fp, good_count) if good_count else 0.0

    by_defect = {
        defect: DefectRecall(
            total=defect_totals[defect],
            caught=defect_caught[defect],
            recall=_rate(defect_caught[defect], defect_totals[defect])
            if defect_totals[defect]
            else 1.0,
        )
        for defect in _DEFECT_TYPES
    }

    return ValidatorMetrics(
        total=len(cases),
        good_count=good_count,
        bad_count=bad_count,
        tp=tp,
        fp=fp,
        tn=tn,
        fn=fn,
        precision=precision,
        recall=recall,
        false_reject_rate=false_reject_rate,
        by_defect=by_defect,
        prompt_version=prompt_version,
        failures=failures,
    )


def _extract_reject_codes(validation: Mapping[UUID, Mapping[str, Any]]) -> list[str]:
    codes: list[str] = []
    for entry in validation.values():
        for reason in entry.get("reasons", ()):
            if isinstance(reason, Mapping) and "code" in reason:
                codes.append(str(reason["code"]))
    return list(dict.fromkeys(codes))


def _rate(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 0.0
