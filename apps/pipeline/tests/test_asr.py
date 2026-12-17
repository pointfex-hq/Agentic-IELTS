"""ASR: cleaning a provider's reply, aligning it to a script, the pipeline node and WER."""

import logging
import math
import shutil
import wave
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO
from uuid import UUID, uuid4

import pytest
from asr.align import align_to_script, align_words, share_time
from asr.base import ASRProviderError, GoogleCloudSpeechToTextProvider, OpenAIWhisperProvider
from asr.transcribe import _convert_to_wav, asr_provider_from_env, transcribe
from asr.transcribe import main as transcribe_main
from graphs.generation import GenerationState
from models import Script, Speaker, Turn

from listening_core.audio_store import audio_key
from listening_core.schemas.transcript import Segment, Transcript, Word
from listening_core.transcripts import find_quote

if TYPE_CHECKING:
    from eval_tts_asr import word_error_rate
    from synthesize_audio import AudioTurn, SynthesizedAudio
    from transcribe_align import transcribe_align
    from wer import main as wer_main
else:
    import importlib.util

    from nodes.synthesize_audio import AudioTurn, SynthesizedAudio
    from nodes.transcribe_align import transcribe_align

    # `scripts` is also the name of the repository's own scripts folder.
    _spec = importlib.util.spec_from_file_location(
        "wer", Path(__file__).resolve().parents[1] / "scripts" / "wer.py"
    )
    _wer = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_wer)
    wer_main, word_error_rate = _wer.main, _wer.word_error_rate

AUDIO_ID = UUID("00000000-0000-4000-8000-0000000000a9")


def _spoken(text: str, *, start_s: float = 0.0, step_s: float = 0.5) -> list[Word]:
    """Each word takes ``step_s`` seconds, without a pause."""
    return [
        Word(w=word, start_s=start_s + i * step_s, end_s=start_s + (i + 1) * step_s)
        for i, word in enumerate(text.split())
    ]


def _reply(text: str, words: list[Word], speaker: str = "unknown") -> Transcript:
    """What a provider adapter returns: one segment with the whole text."""
    segment = Segment(start_s=0, end_s=99, speaker=speaker, text=text, words=words)
    return Transcript(audio_id=uuid4(), source="asr", segments=[segment])


def _script(*turns: tuple[str, str]) -> Script:
    return Script(
        turns=[Turn(speaker_id=speaker, text=text) for speaker, text in turns],
        speakers=[
            Speaker(id=speaker, accent="british", gender="female")
            for speaker in dict.fromkeys(speaker for speaker, _ in turns)
        ],
        planted_facts=[],
    )


def _times(words: list[Word]) -> list[tuple[str, float, float]]:
    return [(word.w, round(word.start_s, 3), round(word.end_s, 3)) for word in words]


class FakeASR:
    """Returns a scripted reply and records what it was asked to transcribe."""

    name = "fake_asr"

    def __init__(self, reply: Transcript | Exception, name: str = "fake_asr") -> None:
        self.reply = reply
        self.name = name
        self.heard: list[tuple[str, bytes]] = []

    def transcribe(self, audio_path: Path, language: str = "en") -> Transcript:
        self.heard.append((audio_path.suffix, audio_path.read_bytes()))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


class FakeStore:
    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files

    def put(self, key: str, data: bytes | Path, content_type: str = "audio/mpeg") -> None:
        raise AssertionError("the node must not write audio")

    def open(self, key: str) -> BinaryIO:
        return BytesIO(self.files[key])

    def exists(self, key: str) -> bool:
        return key in self.files

    def delete(self, key: str) -> None:
        raise AssertionError("the node must not delete audio")


# --------------------------------------------------------------------------- alignment


def test_perfect_match_takes_every_heard_time() -> None:
    result = align_words(["Good morning, Anna.", "It's ten."], _spoken("good morning anna its 10"))
    assert result.coverage == 1.0
    assert [_times(words) for words in result.words] == [
        [("Good", 0, 0.5), ("morning,", 0.5, 1), ("Anna.", 1, 1.5)],
        [("It's", 1.5, 2), ("ten.", 2, 2.5)],
    ]


def test_extra_heard_words_are_ignored() -> None:
    result = align_words(["the garden room"], _spoken("um the big garden room"))
    assert result.coverage == 1.0
    assert _times(result.words[0]) == [("the", 0.5, 1), ("garden", 1.5, 2), ("room", 2, 2.5)]


def test_missed_words_are_spread_over_the_gap() -> None:
    heard = [Word(w="meet", start_s=0, end_s=1), Word(w="gate", start_s=4, end_s=5)]
    result = align_words(["meet at the west gate"], heard)
    assert result.coverage == pytest.approx(2 / 5)
    # 3 s for "at", "the" and "west": 2, 3 and 4 letters of 9
    assert _times(result.words[0]) == [
        ("meet", 0, 1),
        ("at", 1, 1.667),
        ("the", 1.667, 2.667),
        ("west", 2.667, 4),
        ("gate", 4, 5),
    ]


def test_misheard_words_share_the_time_of_what_was_heard() -> None:
    result = align_words(["call Mrs Greenwood now"], _spoken("call mrs greenfield now"))
    assert result.coverage == pytest.approx(3 / 4)
    assert _times(result.words[0])[2] == ("Greenwood", 1, 1.5)


def test_one_wrong_word_does_not_squeeze_a_long_missed_phrase() -> None:
    heard = [
        Word(w="start", start_s=0, end_s=1),
        Word(w="uh", start_s=1, end_s=1.2),
        Word(w="end", start_s=9, end_s=10),
    ]
    words = align_words(["start several words nobody recognised end"], heard).words[0]
    assert (words[1].start_s, words[4].end_s) == (1, 9)


@pytest.mark.parametrize(
    ("text", "heard"),
    [
        ("It is G-R-E-E-N.", "it is green"),
        ("It is green.", "it is G R E E N"),
        ("Room fifteen, twenty-five pounds", "room 15 25 pounds"),
        ("The fourteenth, the twenty-third or the thirtieth.", "the 14th the 23rd or the 30th"),
        ("the bookshop", "the book shop"),
        ("It\u2019s Anna\u2019s", "it's anna's"),
    ],
)
def test_other_spellings_of_the_same_words_match(text: str, heard: str) -> None:
    assert align_words([text], _spoken(heard)).coverage == 1.0


def test_words_missed_at_the_edges_stay_next_to_the_heard_ones() -> None:
    result = align_words(["oh well yes indeed"], [Word(w="well", start_s=3, end_s=4)])
    assert _times(result.words[0]) == [
        ("oh", 3, 3),
        ("well", 3, 4),
        ("yes", 4, 4),
        ("indeed", 4, 4),
    ]


def test_words_without_a_duration_share_their_neighbours_time() -> None:
    words = [
        Word(w=w, start_s=start, end_s=end)
        for w, start, end in (("so", 1, 1), ("ab", 1, 3), ("cd", 3, 3), ("ef", 4, 5))
    ]
    assert _times(share_time(words)) == [
        ("so", 1, 1.667),
        ("ab", 1.667, 2.333),
        ("cd", 2.333, 3),
        ("ef", 4, 5),
    ]
    assert share_time(words[:1]) == []


def test_times_never_go_backwards_whatever_was_heard() -> None:
    script = "the quick brown fox jumps over the lazy dog and the cat sat on the mat"
    for heard in (
        "the the quick fox over jumps lazy the dog dog and cat",
        "nothing in common at all here",
        "mat the on sat cat the and dog",
    ):
        words = align_words([script], _spoken(heard)).words[0]
        assert [word.w for word in words] == script.split()
        times = [second for word in words for second in (word.start_s, word.end_s)]
        assert times == sorted(times)


def test_alignment_needs_words() -> None:
    for texts, heard in (([], _spoken("a")), (["\u2014"], _spoken("a")), (["a"], [])):
        with pytest.raises(ValueError, match="both sides"):
            align_words(texts, heard)


def test_align_to_script_keeps_the_script_words_and_speakers(
    caplog: pytest.LogCaptureFixture,
) -> None:
    script = _script(("Anna", "Hello there, Ben."), ("Ben", "Hi \u2014 is it Greenwood?"))
    heard = _reply("", _spoken("hello there ben hi is it greenwood"))
    with caplog.at_level(logging.INFO, logger="asr"):
        result = align_to_script(heard, script, audio_id=AUDIO_ID)
    assert (result.source, result.audio_id) == ("script_aligned", AUDIO_ID)
    assert [(s.speaker, s.text, s.start_s, s.end_s) for s in result.segments] == [
        ("Anna", "Hello there, Ben.", 0, 1.5),
        ("Ben", "Hi \u2014 is it Greenwood?", 1.5, 3.5),
    ]
    assert [word.w for word in result.segments[1].words] == ["Hi", "is", "it", "Greenwood?"]
    [record] = caplog.records
    assert record.levelno == logging.INFO and "coverage=100.0%" in record.message


@pytest.mark.parametrize(("missed", "level"), [(1, logging.INFO), (2, logging.WARNING)])
def test_coverage_below_95_percent_is_a_warning(
    missed: int, level: int, caplog: pytest.LogCaptureFixture
) -> None:
    words = [f"word{i}" for i in range(20)]
    with caplog.at_level(logging.INFO, logger="asr"):
        align_to_script(
            _reply("", _spoken(" ".join(words[missed:]))), _script(("a", " ".join(words)))
        )
    [record] = caplog.records
    assert record.levelno == level
    assert f"coverage={100 - 5 * missed}.0%" in record.message


# --------------------------------------------------------------------------- transcribe


def test_transcribe_gives_one_timed_segment_per_sentence(tmp_path: Path) -> None:
    audio = tmp_path / "talk.mp3"
    audio.write_bytes(b"audio")
    asr = FakeASR(
        _reply("Welcome, all. It's 9 o'clock! Ready?", _spoken("Welcome all It's 9 o'clock Ready"))
    )
    result = transcribe(audio, provider=asr, audio_id=AUDIO_ID)
    assert asr.heard == [(".mp3", b"audio")]
    assert (result.source, result.audio_id) == ("asr", AUDIO_ID)
    assert [(s.speaker, s.text, s.start_s, s.end_s) for s in result.segments] == [
        ("unknown", "Welcome, all.", 0, 1),
        ("unknown", "It's 9 o'clock!", 1, 2.5),
        ("unknown", "Ready?", 2.5, 3),
    ]
    assert _times(result.segments[1].words)[1] == ("9", 1.5, 2)


def test_transcribe_keeps_speaker_labels(tmp_path: Path) -> None:
    audio = tmp_path / "talk.wav"
    audio.write_bytes(b"audio")
    reply = Transcript(
        audio_id=uuid4(),
        source="asr",
        segments=[
            Segment(start_s=0, end_s=1, speaker="S1", text="Hi Ben.", words=_spoken("hi ben")),
            Segment(start_s=1, end_s=2, speaker="S2", text="Hi.", words=_spoken("hi", start_s=1)),
        ],
    )
    segments = transcribe(audio, provider=FakeASR(reply)).segments
    assert [(s.speaker, s.text) for s in segments] == [("S1", "Hi Ben."), ("S2", "Hi.")]


def test_transcribe_repairs_overlapping_times_and_rejects_bad_ones(tmp_path: Path) -> None:
    audio = tmp_path / "talk.wav"
    audio.write_bytes(b"audio")
    words = [
        Word(w=" one", start_s=0, end_s=1),
        Word(w="...", start_s=1, end_s=1),
        Word(w="two", start_s=0.8, end_s=0.9),
    ]
    result = transcribe(audio, provider=FakeASR(_reply("One two", words)))
    assert _times(result.segments[0].words) == [("One", 0, 0.5), ("two", 0.5, 1)]
    for text, bad in (
        ("", []),
        ("Words but no times", []),
        ("\u2014", _spoken("words")),
        ("x", [Word(w="x", start_s=math.nan, end_s=1)]),
    ):
        with pytest.raises(ASRProviderError, match="fake_asr returned"):
            transcribe(audio, provider=FakeASR(_reply(text, bad)))


def test_google_gets_a_wav_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def convert(source: Path, target: Path) -> Path:
        target.write_bytes(b"wav of " + source.read_bytes())
        return target

    monkeypatch.setattr("asr.transcribe._convert_to_wav", convert)
    audio = tmp_path / "talk.mp3"
    audio.write_bytes(b"audio")
    asr = FakeASR(_reply("Hi", _spoken("hi")), name=GoogleCloudSpeechToTextProvider.name)
    transcribe(audio, provider=asr)
    assert asr.heard == [(".wav", b"wav of audio")]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg converts real audio")
def test_wav_conversion(tmp_path: Path) -> None:
    source = tmp_path / "stereo.wav"
    with wave.open(str(source), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(44100)
        out.writeframes(bytes(4 * 44100))
    with wave.open(str(_convert_to_wav(source, tmp_path / "audio.wav"))) as converted:
        assert (converted.getnchannels(), converted.getframerate()) == (1, 16000)
        assert converted.getnframes() == pytest.approx(16000, abs=20)
    (tmp_path / "bad.mp3").write_text("not audio")
    with pytest.raises(ASRProviderError, match=r"could not read bad\.mp3"):
        _convert_to_wav(tmp_path / "bad.mp3", tmp_path / "bad.wav")


def test_provider_from_env() -> None:
    assert asr_provider_from_env({}) is None
    assert asr_provider_from_env({"OPENAI_API_KEY": "for the LLM"}) is None  # no surprise bill
    whisper = asr_provider_from_env({"ASR_PROVIDER": "openai_whisper", "ASR_API_KEY": "key"})
    assert isinstance(whisper, OpenAIWhisperProvider) and whisper._api_key == "key"
    google = asr_provider_from_env(
        {
            "ASR_PROVIDER": "google_cloud_speech_to_text",
            "ASR_API_KEY": "token",
            "GOOGLE_CLOUD_PROJECT": "project",
        }
    )
    assert isinstance(google, GoogleCloudSpeechToTextProvider)
    with pytest.raises(ValueError, match="Unsupported ASR_PROVIDER 'whisper'"):
        asr_provider_from_env({"ASR_PROVIDER": "whisper"})
    with pytest.raises(ValueError, match="ASR_API_KEY"):
        asr_provider_from_env({"ASR_PROVIDER": "openai_whisper"})


def test_transcribe_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    audio = tmp_path / "talk.mp3"
    audio.write_bytes(b"audio")
    with pytest.raises(SystemExit):
        transcribe_main([str(audio)])
    assert "set ASR_PROVIDER" in capsys.readouterr().err
    asr = FakeASR(_reply("Hi there.", _spoken("hi there")))
    monkeypatch.setattr("asr.transcribe.asr_provider_from_env", lambda: asr)
    transcribe_main([str(audio)])
    printed = Transcript.model_validate_json(capsys.readouterr().out)
    assert [segment.text for segment in printed.segments] == ["Hi there."]


# --------------------------------------------------------------------------- pipeline node


@pytest.fixture(autouse=True)
def no_configured_asr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ASR_PROVIDER", raising=False)


def _tts_state() -> GenerationState:
    script = _script(("Anna", "Hello there."), ("Ben", "Is it Greenwood?"))
    timings = [(0.0, 1.0), (1.5, 3.0)]
    return GenerationState(
        section_no=1,
        script=script,
        audio_id=AUDIO_ID,
        audio=SynthesizedAudio(
            duration_s=3.0,
            sample_rate=16000,
            speakers=["Anna", "Ben"],
            turns=[
                AudioTurn(
                    index=i, speaker_id=turn.speaker_id, text=turn.text, start_s=start, end_s=end
                )
                for i, (turn, (start, end)) in enumerate(zip(script.turns, timings, strict=True))
            ],
        ),
    )


STORE = FakeStore({audio_key(AUDIO_ID): b"stored mp3"})
HEARD = [
    Word(w="hello", start_s=0.1, end_s=0.5),
    Word(w="there", start_s=0.5, end_s=1.2),  # runs past the end of the turn
    Word(w="is", start_s=1.4, end_s=1.8),  # starts before the turn
    Word(w="it", start_s=1.8, end_s=2.0),
    Word(w="greenwood", start_s=2.0, end_s=2.9),
]


def test_node_without_asr_keeps_turn_timings() -> None:
    result = transcribe_align(_tts_state())
    assert result.transcript is not None and not result.needs_transcript_review
    assert result.transcript.source == "script_aligned"
    assert [segment.words for segment in result.transcript.segments] == [[], []]


def test_node_adds_word_times_inside_the_measured_turns() -> None:
    asr = FakeASR(_reply("Hello there. Is it Greenwood?", HEARD))
    result = transcribe_align(_tts_state(), asr=asr, store=STORE)
    assert asr.heard == [(".mp3", b"stored mp3")]
    transcript = result.transcript
    assert transcript is not None and not result.needs_transcript_review
    assert (transcript.source, transcript.audio_id) == ("script_aligned", AUDIO_ID)
    assert [(s.start_s, s.end_s) for s in transcript.segments] == [(0.0, 1.0), (1.5, 3.0)]
    assert _times(transcript.segments[0].words) == [("Hello", 0.1, 0.5), ("there.", 0.5, 1.0)]
    assert _times(transcript.segments[1].words)[0] == ("Is", 1.5, 1.8)
    # Evidence is now found at word level.
    assert find_quote(transcript, "Greenwood") == (2.0, 2.9, 100)


def test_node_gives_every_word_a_time_inside_its_turn() -> None:
    """A one-word quote must not lose its evidence because the ASR time drifted."""
    late = [word.model_copy(update={"start_s": 3.2, "end_s": 3.4}) for word in HEARD[4:]]
    asr = FakeASR(_reply("Hello there. Is it Greenwood?", HEARD[:4] + late))
    transcript = transcribe_align(_tts_state(), asr=asr, store=STORE).transcript
    assert transcript is not None
    found = find_quote(transcript, "Greenwood")
    assert found is not None and 1.5 <= found[0] < found[1] <= 3.0

    # Nothing was heard during the second turn: it keeps its turn timing.
    early = [word.model_copy(update={"start_s": 1.2, "end_s": 1.4}) for word in HEARD[2:]]
    asr = FakeASR(_reply("Hello there. Is it Greenwood?", HEARD[:2] + early))
    transcript = transcribe_align(_tts_state(), asr=asr, store=STORE).transcript
    assert transcript is not None and transcript.segments[1].words == []
    assert find_quote(transcript, "Greenwood") == (1.5, 3.0, 100)


def test_node_keeps_turn_timings_when_the_asr_fails(caplog: pytest.LogCaptureFixture) -> None:
    asr = FakeASR(ASRProviderError("HTTP 500"))
    result = transcribe_align(_tts_state(), asr=asr, store=STORE)
    assert result.transcript == transcribe_align(_tts_state()).transcript
    assert "keeping turn timings: HTTP 500" in caplog.text


def test_node_only_transcribes_a_real_recording_and_asks_for_review() -> None:
    state = GenerationState(section_no=1, audio_id=AUDIO_ID)
    with pytest.raises(ValueError, match="ASR_PROVIDER"):
        transcribe_align(state, store=STORE)
    result = transcribe_align(
        state, asr=FakeASR(_reply("Hello there. Is it Greenwood?", HEARD)), store=STORE
    )
    assert result.needs_transcript_review
    assert result.transcript is not None
    assert (result.transcript.source, result.transcript.audio_id) == ("asr", AUDIO_ID)
    assert len(result.transcript.segments) == 2
    saved = GenerationState.model_validate(result.model_dump(mode="json"))
    assert saved == result  # the flag survives a checkpoint
    failing = FakeASR(ASRProviderError("HTTP 500"))
    with pytest.raises(ASRProviderError):  # nothing to fall back to
        transcribe_align(state, asr=failing, store=STORE)


# --------------------------------------------------------------------------- WER


@pytest.mark.parametrize(
    ("reference", "recognised", "expected"),
    [
        ("The cat sat.", "the CAT, sat", 0.0),
        ("the cat sat down", "the cat sat", 1 / 4),  # deletion
        ("the cat sat", "the big cat sat", 1 / 3),  # insertion
        ("the cat sat", "the hat sat", 1 / 3),  # substitution
        ("the cat", "a dog ran away", 2.0),  # more errors than words
        ("", "", 0.0),
    ],
)
def test_word_error_rate(reference: str, recognised: str, expected: float) -> None:
    assert word_error_rate(reference, recognised) == pytest.approx(expected)


def test_wer_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    reference, text, transcript = (tmp_path / name for name in ("ref.txt", "asr.txt", "asr.json"))
    reference.write_text("[Anna]: Hello there.\n[Ben]: Hi Anna!\n")
    text.write_text("hello there hi hannah")
    transcript.write_text(_reply("Hello there. Hi Anna.", []).model_dump_json())
    wer_main([str(reference), str(text)])
    wer_main([str(reference), str(transcript)])
    assert capsys.readouterr().out == "WER 25.0%\nWER 0.0%\n"
