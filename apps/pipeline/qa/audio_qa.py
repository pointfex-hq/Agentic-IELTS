"""Audio quality checks (L-12): duration, loudness, true peak, silence and speaking rate.

``measure`` asks ffmpeg for the numbers, ``evaluate`` turns them into a ``QAReport``. A
failed check means the clip must not be used as it is; a warning asks a human to listen.
Nothing here changes the audio except ``normalize_loudness``, which writes a new file.
"""

import json
import math
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from listening_core.schemas.transcript import Transcript


@dataclass(frozen=True)
class QALimits:
    """The thresholds. Pass another instance to ``qa_audio`` to change them."""

    # check_script accepts 90-110 % of the target's words, and speech runs at 130-170 wpm
    # instead of 150: a good clip can be 79-127 % of its target, plus pauses between turns.
    duration_tolerance: float = 0.30
    target_lufs: float = -16.0
    lufs_tolerance: float = 2.0
    clipping_dbtp: float = 0.0  # at or above full scale the waveform is clipped
    headroom_dbtp: float = -1.0  # above this, a lossy re-encode can clip
    silence_noise_db: float = -45.0  # quieter than this counts as silence
    max_silence_s: float = 3.0
    min_wpm: float = 130.0
    max_wpm: float = 170.0


DEFAULT_LIMITS = QALimits()
NORMALIZED_PEAK_DBTP = -1.5

CheckStatus = Literal["pass", "warning", "fail", "skipped"]


class QACheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    status: CheckStatus
    value: float | None
    unit: str
    expected: str
    note: str = ""


class QAReport(BaseModel):
    """Stored in ``audios.qa_report``."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["pass", "fail"]
    duration_s: float
    loudness_lufs: float | None  # None: the clip is silent
    true_peak_dbtp: float | None
    longest_silence_s: float
    words_per_minute: float | None  # None: no usable transcript
    checks: list[QACheck]

    def lines(self) -> list[str]:
        """The readable report printed by ``listening-gen qa``."""
        rows = [f"Audio QA: {self.status.upper()}"]
        for check in self.checks:
            value = "-" if check.value is None else f"{check.value:.1f} {check.unit}"
            note = f"  ({check.note})" if check.note else ""
            rows.append(
                f"  {check.status.upper():<8}{check.name:<16}{value:<14}"
                f"expected {check.expected}{note}"
            )
        return rows


class AudioQAError(RuntimeError):
    """The audio could not be measured: missing ffmpeg, or a file ffmpeg cannot read."""


@dataclass(frozen=True)
class Measurement:
    duration_s: float
    loudness_lufs: float | None
    true_peak_dbtp: float | None
    silences: tuple[tuple[float, float], ...]  # (start_s, length_s)


# --------------------------------------------------------------------------- ffmpeg


def _run(arguments: list[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            arguments, check=True, capture_output=True, text=True, errors="replace"
        )
    except FileNotFoundError as exc:
        raise AudioQAError(f"audio QA needs {arguments[0]} on PATH") from exc
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.strip().splitlines()
        raise AudioQAError(
            f"{arguments[0]} could not read the audio: {detail[-1] if detail else 'no detail'}"
        ) from exc


def _loudnorm(limits: QALimits) -> str:
    # dual_mono: TTS clips are mono but are heard on two speakers, which is 3 LU louder than
    # the plain mono measurement says. Stereo files are not affected.
    return (
        f"loudnorm=I={limits.target_lufs}:TP={NORMALIZED_PEAK_DBTP}:LRA=11:dual_mono=true"
        ":print_format=json"
    )


def _probe(path: Path) -> tuple[float, int]:
    """Duration in seconds and sample rate of the first audio stream."""
    result = _run(
        [
            "ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
            "format=duration:stream=sample_rate", "-of", "json", str(path),
        ]
    )  # fmt: skip
    payload = json.loads(result.stdout)
    try:
        duration_s = float(payload["format"]["duration"])
        sample_rate = int(payload["streams"][0]["sample_rate"])
    except (KeyError, IndexError, ValueError) as exc:
        raise AudioQAError(f"{path.name} has no readable audio stream") from exc
    if not duration_s > 0:
        raise AudioQAError(f"{path.name} is empty")
    return duration_s, sample_rate


_LOUDNORM_JSON = re.compile(r"\{[^{}]*\"input_i\"[^{}]*\}")
_SILENCE_START = re.compile(r"silence_start:\s*(-?[\d.]+)")
_SILENCE_END = re.compile(r"silence_end:\s*(-?[\d.]+)")


def parse_loudnorm(log: str) -> dict[str, float]:
    """The numbers of loudnorm's JSON block (``-inf`` for a silent clip)."""
    match = _LOUDNORM_JSON.search(log)
    if match is None:
        raise AudioQAError("ffmpeg printed no loudness measurement")
    values = json.loads(match.group(0))
    return {name: float(value) for name, value in values.items() if name != "normalization_type"}


def parse_silences(log: str, duration_s: float) -> tuple[tuple[float, float], ...]:
    """(start, length) of each silence. One that is still open at the end runs to the end."""
    silences: list[tuple[float, float]] = []
    start: float | None = None
    for line in log.splitlines():
        if found := _SILENCE_START.search(line):
            start = max(0.0, float(found.group(1)))
        elif (found := _SILENCE_END.search(line)) and start is not None:
            silences.append((start, float(found.group(1)) - start))
            start = None
    if start is not None:
        silences.append((start, max(0.0, duration_s - start)))
    return tuple(silences)


def measure(path: Path, limits: QALimits = DEFAULT_LIMITS) -> Measurement:
    duration_s, _ = _probe(path)
    filters = f"silencedetect=noise={limits.silence_noise_db}dB:d=0.5,{_loudnorm(limits)}"
    log = _run(
        [
            "ffmpeg", "-hide_banner", "-nostats", "-nostdin", "-i", str(path), "-map", "0:a:0",
            "-af", filters, "-f", "null", "-",
        ]
    ).stderr  # fmt: skip
    loudness = parse_loudnorm(log)
    return Measurement(
        duration_s,
        _finite(loudness["input_i"]),
        _finite(loudness["input_tp"]),
        parse_silences(log, duration_s),
    )


def _finite(value: float) -> float | None:
    return value if math.isfinite(value) else None  # JSONB cannot store -inf


# --------------------------------------------------------------------------- checks


def words_per_minute(transcript: Transcript) -> float | None:
    """Words over the time somebody is speaking: pauses between turns do not count."""
    words = sum(len(segment.text.split()) for segment in transcript.segments)
    spoken_s = sum(segment.end_s - segment.start_s for segment in transcript.segments)
    return words * 60 / spoken_s if words and spoken_s > 0 else None


def _duration_check(duration_s: float, target_s: float | None, limits: QALimits) -> QACheck:
    if target_s is None:
        return QACheck(
            name="duration",
            status="skipped",
            value=duration_s,
            unit="s",
            expected="the section target",
            note="section not known",
        )
    low = target_s * (1 - limits.duration_tolerance)
    high = target_s * (1 + limits.duration_tolerance)
    return QACheck(
        name="duration",
        status="pass" if low <= duration_s <= high else "fail",
        value=duration_s,
        unit="s",
        expected=f"{low:.0f} to {high:.0f} s",
    )


def _loudness_check(loudness: float | None, limits: QALimits) -> QACheck:
    low = limits.target_lufs - limits.lufs_tolerance
    high = limits.target_lufs + limits.lufs_tolerance
    note = ""
    if loudness is None:
        note = "the clip is silent"
    elif loudness < low:
        note = "too quiet"
    elif loudness > high:
        note = "too loud"
    return QACheck(
        name="loudness",
        status="fail" if note else "pass",
        value=loudness,
        unit="LUFS",
        expected=f"{low:.0f} to {high:.0f} LUFS",
        note=note,
    )


def _peak_check(peak: float | None, limits: QALimits) -> QACheck:
    status: CheckStatus = "pass"
    note = ""
    if peak is None:
        status, note = "skipped", "the clip is silent"
    elif peak >= limits.clipping_dbtp:
        status, note = "fail", "clipping"
    elif peak > limits.headroom_dbtp:
        status, note = "warning", "little headroom"
    return QACheck(
        name="true_peak",
        status=status,
        value=peak,
        unit="dBTP",
        expected=f"at most {limits.headroom_dbtp:.0f} dBTP",
        note=note,
    )


def _silence_check(silences: tuple[tuple[float, float], ...], limits: QALimits) -> QACheck:
    start, length = max(silences, key=lambda item: item[1], default=(0.0, 0.0))
    too_long = length > limits.max_silence_s
    return QACheck(
        name="longest_silence",
        status="fail" if too_long else "pass",
        value=length,
        unit="s",
        expected=f"at most {limits.max_silence_s:.0f} s",
        note=f"starts at {start:.1f} s" if too_long else "",
    )


def _pace_check(wpm: float | None, limits: QALimits) -> QACheck:
    note = ""
    status: CheckStatus = "pass"
    if wpm is None:
        status, note = "skipped", "no transcript"
    elif not limits.min_wpm <= wpm <= limits.max_wpm:
        # A slow or a fast speaker can be intended, so a human decides.
        status, note = "warning", "too slow" if wpm < limits.min_wpm else "too fast"
    return QACheck(
        name="speaking_rate",
        status=status,
        value=wpm,
        unit="wpm",
        expected=f"{limits.min_wpm:.0f} to {limits.max_wpm:.0f} wpm",
        note=note,
    )


def evaluate(
    measured: Measurement,
    transcript: Transcript | None = None,
    *,
    target_duration_s: float | None = None,
    limits: QALimits = DEFAULT_LIMITS,
) -> QAReport:
    """Compare the numbers with the limits. Any failed check fails the clip; warnings do not."""
    wpm = None if transcript is None else words_per_minute(transcript)
    checks = [
        _duration_check(measured.duration_s, target_duration_s, limits),
        _loudness_check(measured.loudness_lufs, limits),
        _peak_check(measured.true_peak_dbtp, limits),
        _silence_check(measured.silences, limits),
        _pace_check(wpm, limits),
    ]
    return QAReport(
        status="fail" if any(check.status == "fail" for check in checks) else "pass",
        duration_s=measured.duration_s,
        loudness_lufs=measured.loudness_lufs,
        true_peak_dbtp=measured.true_peak_dbtp,
        longest_silence_s=max((length for _, length in measured.silences), default=0.0),
        words_per_minute=wpm,
        checks=checks,
    )


def qa_audio(
    path: Path,
    transcript: Transcript | None = None,
    *,
    target_duration_s: float | None = None,
    limits: QALimits = DEFAULT_LIMITS,
) -> QAReport:
    """Measure one audio file and check it. Raises ``AudioQAError`` if it cannot be read."""
    return evaluate(
        measure(path, limits), transcript, target_duration_s=target_duration_s, limits=limits
    )


# --------------------------------------------------------------------------- normalization


def normalize_loudness(path: Path, limits: QALimits = DEFAULT_LIMITS) -> Path:
    """Write ``<name>.normalized<ext>`` next to ``path`` at the target loudness; return it.

    Two-pass loudnorm: the first pass measures, the second applies one constant gain where
    the peak limit allows it. The timing does not change, so transcripts stay valid.
    """
    _, sample_rate = _probe(path)
    measured = parse_loudnorm(
        _run(
            [
                "ffmpeg", "-hide_banner", "-nostats", "-nostdin", "-i", str(path), "-map",
                "0:a:0", "-af", _loudnorm(limits), "-f", "null", "-",
            ]
        ).stderr
    )  # fmt: skip
    if not math.isfinite(measured["input_i"]):
        raise AudioQAError(f"{path.name} is silent and cannot be normalized")
    second_pass = (
        f"{_loudnorm(limits)}:linear=true"
        f":measured_I={measured['input_i']}:measured_TP={measured['input_tp']}"
        f":measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}"
        f":offset={measured['target_offset']}"
    )
    output = path.with_name(f"{path.stem}.normalized{path.suffix}")
    codec = ["-codec:a", "libmp3lame", "-q:a", "2"] if path.suffix.lower() == ".mp3" else []
    _run(
        [
            "ffmpeg", "-y", "-hide_banner", "-nostats", "-nostdin", "-i", str(path), "-map",
            "0:a:0", "-af", second_pass, "-ar", str(sample_rate), *codec, str(output),
        ]
    )  # fmt: skip
    return output
