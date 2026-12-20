# TTS and ASR provider evaluation

This note compares four candidates only; it does not select a provider. Run the
benchmark with credentials in the environment and fill in the pricing placeholders
in [`tts_asr_prices.yaml`](../../apps/pipeline/seed/tts_asr_prices.yaml). The price
file is JSON-compatible YAML so the runner can parse it using the Python standard
library without adding a dependency.

## Benchmark candidates

| Type | Candidate | Credential environment variables |
|---|---|---|
| TTS | ElevenLabs | `ELEVENLABS_API_KEY` |
| TTS | Google Cloud Text-to-Speech | `GOOGLE_CLOUD_ACCESS_TOKEN` |
| ASR | OpenAI Whisper API | `OPENAI_API_KEY` |
| ASR | Google Cloud Speech-to-Text | `GOOGLE_CLOUD_ACCESS_TOKEN`, `GOOGLE_CLOUD_PROJECT` |

The benchmark calls Google Cloud with an OAuth access token. Supply a current token
through `GOOGLE_CLOUD_ACCESS_TOKEN`; the benchmark does not read local credential
files or refresh tokens.

The pipeline itself (`TTS_PROVIDER=google_cloud_text_to_speech`) takes either an API key or
an access token in `TTS_API_KEY`. Use an API key for a batch: an access token (it starts
with `ya29.`) expires after about an hour.

## Fixed samples

| Sample | Section style | Coverage |
|---|---|---|
| `section1-booking-dialogue` | Section 1 transactional dialogue | Dates, fee correction, spelled surname, phone number and address |
| `section2-community-announcement` | Section 2 social monologue | Opening times, directions, schedules and announcements |
| `section3-student-discussion` | Section 3 education discussion | Three speakers, opinions, disagreement and a changed view |
| `section4-academic-lecture` | Section 4 academic monologue | Signposting, technical terms and connected explanation |
| `accent-and-numbers-dialogue` | Accent and number stress sample | Dates, currency, postcode, telephone number and self-correction |

The scripts are short, fixed comparison samples, not complete IELTS section scripts.
The benchmark strips speaker labels before counting characters and computing WER.
TTS dialogue turns use separate voices where available; they are synthesized with
separate single-voice calls and concatenated locally with a 350 ms pause.

## Benchmark results

The runner updates only the marked results section below. It retains existing
Listening notes when rerun. Generated WAV files are kept in the system temporary
directory by default for a human to listen to.

<!-- benchmark-results:start -->
### TTS comparison

| Provider | Sample | Status | Voices | Accents/languages | Multi-speaker support | SSML/pauses | Characters | Audio seconds | Latency seconds | Estimated USD/audio hour | Rate-limit evidence | Sample audio | Listening notes |
|---|---|---|---|---|---|---|---:|---:|---:|---:|---|---|---|
| ElevenLabs | section1-booking-dialogue | Skipped: ELEVENLABS_API_KEY is not set | — | — | Native multi-speaker conversation is available on select models; this benchmark makes separate single-voice calls per turn. | Break/pause handling depends on the selected model; benchmark requests use plain text. | — | — | — | — | Not queried | — |  |
| ElevenLabs | section2-community-announcement | Skipped: ELEVENLABS_API_KEY is not set | — | — | Native multi-speaker conversation is available on select models; this benchmark makes separate single-voice calls per turn. | Break/pause handling depends on the selected model; benchmark requests use plain text. | — | — | — | — | Not queried | — |  |
| ElevenLabs | section3-student-discussion | Skipped: ELEVENLABS_API_KEY is not set | — | — | Native multi-speaker conversation is available on select models; this benchmark makes separate single-voice calls per turn. | Break/pause handling depends on the selected model; benchmark requests use plain text. | — | — | — | — | Not queried | — |  |
| ElevenLabs | section4-academic-lecture | Skipped: ELEVENLABS_API_KEY is not set | — | — | Native multi-speaker conversation is available on select models; this benchmark makes separate single-voice calls per turn. | Break/pause handling depends on the selected model; benchmark requests use plain text. | — | — | — | — | Not queried | — |  |
| ElevenLabs | accent-and-numbers-dialogue | Skipped: ELEVENLABS_API_KEY is not set | — | — | Native multi-speaker conversation is available on select models; this benchmark makes separate single-voice calls per turn. | Break/pause handling depends on the selected model; benchmark requests use plain text. | — | — | — | — | Not queried | — |  |
| Google Cloud Text-to-Speech | section1-booking-dialogue | Skipped: GOOGLE_CLOUD_ACCESS_TOKEN is not set | — | — | Experimental Studio two-speaker grouping is documented; this adapter uses text:synthesize one voice at a time. | SSML is supported; benchmark requests use plain text. | — | — | — | — | Not queried | — |  |
| Google Cloud Text-to-Speech | section2-community-announcement | Skipped: GOOGLE_CLOUD_ACCESS_TOKEN is not set | — | — | Experimental Studio two-speaker grouping is documented; this adapter uses text:synthesize one voice at a time. | SSML is supported; benchmark requests use plain text. | — | — | — | — | Not queried | — |  |
| Google Cloud Text-to-Speech | section3-student-discussion | Skipped: GOOGLE_CLOUD_ACCESS_TOKEN is not set | — | — | Experimental Studio two-speaker grouping is documented; this adapter uses text:synthesize one voice at a time. | SSML is supported; benchmark requests use plain text. | — | — | — | — | Not queried | — |  |
| Google Cloud Text-to-Speech | section4-academic-lecture | Skipped: GOOGLE_CLOUD_ACCESS_TOKEN is not set | — | — | Experimental Studio two-speaker grouping is documented; this adapter uses text:synthesize one voice at a time. | SSML is supported; benchmark requests use plain text. | — | — | — | — | Not queried | — |  |
| Google Cloud Text-to-Speech | accent-and-numbers-dialogue | Skipped: GOOGLE_CLOUD_ACCESS_TOKEN is not set | — | — | Experimental Studio two-speaker grouping is documented; this adapter uses text:synthesize one voice at a time. | SSML is supported; benchmark requests use plain text. | — | — | — | — | Not queried | — |  |

### ASR comparison

| Provider | TTS source | Sample | Status | WER | Word timestamps | Latency seconds | Estimated USD/audio hour | Rate-limit evidence |
|---|---|---|---|---:|---|---:|---:|---|
| OpenAI Whisper API | — | — | Not run: no TTS audio was generated | — | — | — | — | Not queried |
| Google Cloud Speech-to-Text | — | — | Not run: no TTS audio was generated | — | — | — | — | Not queried |
<!-- benchmark-results:end -->

## Decision

## Assumptions

- TTS audio is requested as WAV and concatenated from per-turn WAV responses. Different
  WAV formats from turns of one provider fail explicitly instead of being resampled.
- ASR transcripts use the shared `Transcript` schema. The provider adapter assigns a
  fresh UUID because the provider-neutral `transcribe(audio_path, language)` contract
  does not accept an existing audio ID; speaker labels are `"unknown"` when unavailable.
- Google Cloud uses a short-lived OAuth access token and project ID from environment
  variables, because Speech-to-Text requires OAuth. Text-to-Speech also accepts an API key,
  which the pipeline uses. No credential file is opened by this benchmark.
- The Google Speech-to-Text adapter maps the protocol's default language `"en"` to the
  documented locale code `"en-US"`; other supplied language codes pass through unchanged.
- A `null` price means the cost estimate is unavailable, not zero. Price values are
  human-supplied; the script never substitutes vendor prices or fabricates measurements.
- Rate-limit evidence is taken from response headers when present. These APIs do not
  necessarily return account quota headers, so project/account quotas still need a
  human check in the provider console.
- The candidate capability notes are documentation pointers, not measured audio-quality
  judgments. A human must listen to generated samples and complete Listening notes.

## API references

- [ElevenLabs text-to-speech](https://elevenlabs.io/docs/api-reference/text-to-speech/convert)
- [ElevenLabs voice listing](https://elevenlabs.io/docs/api-reference/voices/search)
- [ElevenLabs model capabilities](https://elevenlabs.io/docs/overview/models)
- [Google Cloud Text-to-Speech synthesize](https://cloud.google.com/text-to-speech/docs/reference/rest/v1/text/synthesize)
- [Google Cloud voice types](https://cloud.google.com/text-to-speech/docs/list-voices-and-types)
- [OpenAI audio transcription](https://platform.openai.com/docs/api-reference/audio/createTranscription)
- [Google Cloud Speech-to-Text V2 recognize](https://cloud.google.com/speech-to-text/v2/docs/reference/rest/v2/projects.locations.recognizers/recognize)

## Running the benchmark

Set the environment variables for providers to evaluate, fill in rates in
`apps/pipeline/seed/tts_asr_prices.yaml`, then run:

```bash
uv run --directory apps/pipeline python -m scripts.eval_tts_asr
```

Missing credentials cause that provider to be marked skipped; the remaining
configured providers still run. API errors are reported rather than converted to
successful-looking empty results. WER is normalized for case and punctuation and
uses standard word-level Levenshtein distance.
