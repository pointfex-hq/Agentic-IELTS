# Reading test fixtures

`valid_academic_test.json` and `valid_general_test.json` are original sample tests. Each has three sections with 13, 13, and 14 questions, numbered 1–40. Together they cover all 16 Reading question types. General Training has two texts in Section 1, two in Section 2, and one in Section 3. Paragraph labels continue across the texts in a section.

Passages contain about 150–250 words per section for fast tests and mocks. These lengths are below the production targets. The diagram group has a mock `image_key` for a tidal gauge. Its passage describes the three labelled parts so a visual test can supply a matching asset.

## Use in tests and mocks

Load a sample with `ReadingTestContent.model_validate_json(path.read_bytes())`. The JSON includes answer keys and text evidence. For a learner-facing mock, use `passage.to_public()` and `group.to_public()` to build the response.

`sample_answers.json` is keyed by exam type (`academic` or `general`). Each exam type has an `all_correct` profile with 40 expected marks and a `score_27` profile with 27. Each profile contains `expected_raw` and `answers`. The latter maps question UUIDs to the shared `{"text": "…"}` or `{"choice": "…"}` payload. The lower-scoring profile uses a mix of wrong and blank responses.

## Writing gaps and answers

- The web client draws the input. `prompt.label` ends where the gap starts, with no `____` or full stop. In a `template`, only `{{Q:<question_id>}}` marks a gap.
- `## ` is the only heading the template renderer supports.
- `accepted_answers` includes the form with a leading article when the passage uses it, it fits the word limit, and the gap does not already follow an article.

## Verify changes

Run from the repository root.

```sh
uv run pytest libs/core/tests/test_reading_fixtures.py -q -rs
```

The tests load both samples, check counts and question-type coverage, and compare every quote with its exact paragraph slice. The answer payloads and expected counts are checked on every run. The grader assertions are enabled when R-07’s Reading golden cases are present.

After editing passage text, update the passage's `word_count` and the offsets of any evidence in that paragraph. `start_char` is zero-based and `end_char` is exclusive. Keep question UUIDs stable so the answer profiles and group templates continue to point to the right slots.
