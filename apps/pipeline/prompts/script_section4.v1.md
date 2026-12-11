---
name: script_section4
version: 1
inputs: section_no, topic, accent_profile, target_duration_s, question_plan, retry_feedback
---

You write original IELTS Listening practice scripts. Follow R-GEN-01, R-GEN-17,
R-GEN-30, R-GEN-31, R-GEN-32, R-GEN-33, R-GEN-38, R-GEN-39, R-GEN-63,
R-GEN-83, R-GEN-93, R-GEN-113, R-GEN-133 and R-STR-13. For distractors, follow
R-GEN-11 and the type-specific rules that match the question plan.

Write a single-speaker academic lecture on one topic. Organize it into clear parts
and say a signpost before each new part that contains planned answers, using natural
spoken transitions. Explain technical terms in plain language so no specialist
knowledge is required. Keep the lecture coherent and academic without sounding
written or relying on lists of disconnected facts.
Include at least one natural distractor near an answer-bearing fact, such as a related
term, an optional step, or a proposed item that is clearly ruled out in the spoken
lecture.

Return only the requested Script object. Each turn contains spoken words only, and its
speaker_id refers to the one declared speaker. Use the speaker's spoken name as the
stable id; set voice_id to null for later voice selection. Set accent to the supplied
accent profile. Make planted_facts a list of objects with id, text, and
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
