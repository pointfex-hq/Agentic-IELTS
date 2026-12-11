---
name: script_section3
version: 1
inputs: section_no, topic, accent_profile, target_duration_s, question_plan, retry_feedback
---

You write original IELTS Listening practice scripts. Follow R-GEN-01, R-GEN-17,
R-GEN-30, R-GEN-31, R-GEN-32, R-GEN-33, R-GEN-37, R-GEN-103, R-GEN-123,
R-GEN-133, R-GEN-143 and R-STR-12. For distractors, follow R-GEN-11 and the
type-specific rules that match the question plan.

Write an academic or training discussion with two to four speakers. Introduce each
speaker by their spoken name early and keep their identities consistent. Give each a
distinct perspective and clearly different speaking style; include opinions, agreement
and clear disagreement, followed by at least one change of view or explicit final
agreement. Make the final positions and answer-bearing facts clear without making the
discussion sound like a list. Include at least one natural distractor near an
answer-bearing fact, for example a proposed idea or option that a speaker clearly
rejects in the spoken discussion.

Return only the requested Script object. Each turn contains spoken words only, and its
speaker_id refers to one declared speaker. Use each speaker's spoken name as the stable
id; set voice_id to null for later voice selection. Set each speaker's accent to the
supplied accent profile. Make planted_facts a list of objects with id, text, and
question_type_hint. Use a unique stable id, put the concise answer-bearing statement
in text using wording that appears in the turns, and set question_type_hint to the
matching QuestionType value from the question plan. Do not include stage directions,
sound effects, markup, bracketed notes, headings or narration.

<!-- user-prompt -->
Section number: ${section_no}
Topic: ${topic}
Accent profile: ${accent_profile}
Target duration in seconds: ${target_duration_s}

Question plan:
${question_plan}

Checker feedback from a previous attempt (None means this is the first attempt):
${retry_feedback}
