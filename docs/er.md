# Platform database (Listening & Reading)

Migrations `0001`–`0004` create and extend these tables. Arrows point from the referenced table to its dependent rows. The hash key identifies cache records, `day` identifies daily LLM spend, and `attempt_id` identifies processed attempts.

```mermaid
erDiagram
    users {
        uuid id PK
        Text email
        Text password_hash
        Text display_name
        Text role
    }
    audios {
        uuid id PK
        Text storage_key
        Float duration_s
        Text source
        JSONB speakers
        Float loudness_lufs
        Text qa_status
        JSONB qa_report
    }
    transcripts {
        uuid id PK
        uuid audio_id
        JSONB segments
        Text source
    }
    audios ||--o{ transcripts : audio_id
    passages {
        uuid id PK
        Text exam_type
        Integer section_no
        Text title
        Text topic
        JSONB texts
        Integer word_count
        Integer difficulty
        JSONB glossary
        Text status
    }
    tests {
        uuid id PK
        Text title
        Text status
        JSONB blueprint
        Text module
        Text exam_type
    }
    sections {
        uuid id PK
        uuid test_id
        Integer section_no
        uuid audio_id
        uuid passage_id
        Text instructions
    }
    tests ||--o{ sections : test_id
    audios ||--o{ sections : audio_id
    passages ||--o{ sections : passage_id
    question_groups {
        uuid id PK
        uuid section_id
        Integer position
        question_type_enum type
        Text instructions
        JSONB word_limit
        JSONB options
        Integer n_correct
        Boolean allow_reuse
        Text image_key
        Text template
    }
    sections ||--o{ question_groups : section_id
    questions {
        uuid id PK
        uuid test_id
        uuid group_id
        Integer number
        JSONB prompt
        JSONB correct_answer
        JSONB accepted_answers
        JSONB evidence
        Text distractor_note
        Integer difficulty
        Text status
        JSONB validation
        JSONB prompt_versions
        Text reject_reason
    }
    tests ||--o{ questions : test_id
    question_groups ||--o{ questions : group_id
    generation_runs {
        uuid id PK
        Integer section_no
        Text topic
        JSONB state
        Text status
        Integer retries
        Numeric cost_usd
        uuid test_id
        Text module
    }
    tests ||--o{ generation_runs : test_id
    attempts {
        uuid id PK
        uuid user_id
        uuid test_id
        Text mode
        ARRAY section_nos
        Text status
        DateTime started_at
        DateTime submitted_at
        Integer raw_score
        Numeric band_estimate
        JSONB section_scores
        Integer current_section
    }
    users ||--o{ attempts : user_id
    tests ||--o{ attempts : test_id
    attempt_sections {
        uuid id PK
        uuid attempt_id
        Integer section_no
        DateTime started_at
        DateTime deadline_at
        Integer audio_play_count
        DateTime last_audio_url_issued_at
    }
    attempts ||--o{ attempt_sections : attempt_id
    answers {
        uuid id PK
        uuid attempt_id
        uuid question_id
        JSONB response
        DateTime saved_at
        Boolean is_correct
        Text reason_code
        ARRAY error_tags
    }
    attempts ||--o{ answers : attempt_id
    questions ||--o{ answers : question_id
    feedback {
        uuid id PK
        uuid answer_id
        JSONB explanation
        Text lang
        Text model
        Text prompt_version
        Text status
    }
    answers ||--o{ feedback : answer_id
    user_type_stats {
        uuid id PK
        uuid user_id
        question_type_enum question_type
        Integer attempted
        Integer correct
        Text module
    }
    users ||--o{ user_type_stats : user_id
    user_error_stats {
        uuid id PK
        uuid user_id
        Text error_tag
        Integer count
        Text module
    }
    users ||--o{ user_error_stats : user_id
    progress_processed_attempts {
        uuid attempt_id
    }
    attempts ||--o{ progress_processed_attempts : attempt_id
    llm_cache {
        Text key
        JSONB response
        Text model
        DateTime expires_at
    }
    llm_daily_spend {
        Date day PK
        Numeric usd
    }
```
