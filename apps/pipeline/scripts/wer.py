"""Word error rate between a reference text and a recognised text.

Usage:
    uv run --directory apps/pipeline python -m scripts.wer reference.txt recognised.txt

Case and punctuation are ignored. Speaker labels at the start of a line ("[Anna]:") are
dropped, because they are not spoken. ``recognised.txt`` can also be the JSON transcript
printed by ``python -m asr.transcribe``.
"""

import argparse
import re
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from listening_core.schemas.transcript import Transcript

if TYPE_CHECKING:
    from eval_tts_asr import word_error_rate
else:
    from scripts.eval_tts_asr import word_error_rate

_SPEAKER_LABEL = re.compile(r"(?m)^\s*\[[^\]\n]+\]:?\s*")


def spoken_text(path: Path) -> str:
    content = path.read_text(encoding="utf-8")
    if path.suffix == ".json":
        segments = Transcript.model_validate_json(content).segments
        return " ".join(segment.text for segment in segments)
    return _SPEAKER_LABEL.sub("", content)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Word error rate between two texts.")
    parser.add_argument("reference", type=Path, help="what was said")
    parser.add_argument("recognised", type=Path, help="what the ASR wrote (text or JSON)")
    args = parser.parse_args(argv)
    rate = word_error_rate(spoken_text(args.reference), spoken_text(args.recognised))
    print(f"WER {rate:.1%}")


if __name__ == "__main__":
    main()
