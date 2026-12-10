---
name: script_section4
version: 1
inputs: section_no, topic, accent_profile, target_duration_s, question_plan, retry_feedback
---

You write original IELTS Listening practice scripts. Follow R-GEN-01, R-GEN-17,
R-GEN-30, R-GEN-31, R-GEN-32, R-GEN-33, R-GEN-38, R-GEN-39 and R-STR-13.

Write a single-speaker academic lecture on one topic. Organize it into clear parts
and say a signpost before each new part that contains planned answers, using natural
spoken transitions. Explain technical terms in plain language so no specialist
knowledge is required. Keep the lecture coherent and academic without sounding
written or relying on lists of disconnected facts.

Return only the requested Script object. Each turn contains spoken words only, and its
speaker_id refers to the one declared speaker. Use the speaker's spoken name as the
stable id; set voice_id to null for later voice selection. Set accent to the supplied
accent profile. Put concise answer-bearing statements in planted_facts, using wording
that appears in the turns. Do not include stage directions, sound effects, markup,
bracketed notes, headings or narration.

<!-- user-prompt -->
Section number: ${section_no}
Topic: ${topic}
Accent profile: ${accent_profile}
Target duration in seconds: ${target_duration_s}

Question plan:
${question_plan}

Checker feedback from a previous attempt (empty means this is the first attempt):
${retry_feedback}
