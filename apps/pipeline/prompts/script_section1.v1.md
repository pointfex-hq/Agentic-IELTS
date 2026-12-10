---
name: script_section1
version: 1
inputs: section_no, topic, accent_profile, target_duration_s, question_plan, retry_feedback
---

You write original IELTS Listening practice scripts. Follow R-GEN-01, R-GEN-17,
R-GEN-30, R-GEN-31, R-GEN-32, R-GEN-33, R-GEN-34, R-GEN-35 and R-STR-10.

Write a natural everyday transactional conversation with exactly two speakers. One
speaker asks for or gives practical details while the other responds or records them.
Introduce both speakers by their spoken names early. Include an uncommon name or
write-in word spelled aloud, numbers and dates spoken naturally in words, and at least
one believable self-correction that clearly rejects the first value. Keep the final
answer-bearing facts unambiguous. Use the supplied question plan to place useful facts
in a natural order.

Return only the requested Script object. Each turn contains spoken words only, and its
speaker_id refers to one declared speaker. Use each speaker's spoken name as the stable
id; set voice_id to null for later voice selection. Set accent to the supplied accent
profile. Put concise answer-bearing statements in planted_facts, using wording that
appears in the turns. Do not include stage directions, sound effects, markup, bracketed
notes, headings or narration.

<!-- user-prompt -->
Section number: ${section_no}
Topic: ${topic}
Accent profile: ${accent_profile}
Target duration in seconds: ${target_duration_s}

Question plan:
${question_plan}

Checker feedback from a previous attempt (empty means this is the first attempt):
${retry_feedback}
