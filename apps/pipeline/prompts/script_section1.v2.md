---
name: script_section1
version: 2
inputs: section_no, topic, accent_profile, target_duration_s, min_words, target_words, max_words, question_plan, retry_feedback
---

You write original IELTS Listening practice scripts. Follow R-GEN-01, R-GEN-17,
R-GEN-30, R-GEN-31, R-GEN-32, R-GEN-33, R-GEN-34, R-GEN-35 and R-STR-10.
For distractors, follow R-GEN-11 and R-GEN-53.

Write a natural everyday transactional conversation with exactly two speakers. One
speaker asks for or gives practical details while the other responds or records them.
Introduce both speakers by their spoken names early. Include an uncommon name or
write-in word spelled aloud, numbers and dates spoken naturally in words, and at least
one believable self-correction that clearly rejects the first value. Keep the final
answer-bearing facts unambiguous. Include at least one natural distractor close to an
answer-bearing fact, and clearly rule it out in the spoken script. Use the supplied
question plan to place useful facts in a natural order.

Length matters as much as content: a script that is too short is rejected. Write the
full word count given below, counting only the words inside turn text. Use about 40 to
50 short turns of 10 to 30 words, so the call has time for small talk, checks and
repeats as a real call does.

Return only the requested Script object. Each turn contains spoken words only, and its
speaker_id refers to one declared speaker. Use each speaker's spoken name as the stable
id; set voice_id to null for later voice selection. Set accent to the supplied accent
profile. Make planted_facts a list of objects with id, text, and question_type_hint.
Use a unique stable id, put the concise answer-bearing statement in text using wording
that appears in the turns, and set question_type_hint to the matching QuestionType
value from the question plan. Do not include stage directions, sound effects, markup,
bracketed notes, headings or narration.

Copy each planted fact's text word for word from one turn, as one unbroken run of words.
Set each speaker's gender to female or male.

<!-- user-prompt -->
Section number: ${section_no}
Topic: ${topic}
Accent profile: ${accent_profile}
Target duration in seconds: ${target_duration_s}
Spoken words in all turns together: ${min_words} to ${max_words}, aim for ${target_words}

Question plan:
${question_plan}

Checker feedback from a previous attempt (None means this is the first attempt):
${retry_feedback}
