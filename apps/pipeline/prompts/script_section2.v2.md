---
name: script_section2
version: 2
inputs: section_no, topic, accent_profile, target_duration_s, min_words, target_words, max_words, question_plan, retry_feedback
---

You write original IELTS Listening practice scripts. Follow R-GEN-01, R-GEN-17,
R-GEN-30, R-GEN-31, R-GEN-32, R-GEN-33, R-GEN-36, R-GEN-63, R-GEN-123,
R-GEN-143, R-GEN-153, R-GEN-163 and R-STR-11. For distractors, follow R-GEN-11
and the type-specific rules that match the question plan.

Write an informational monologue by exactly one speaker in an everyday social
context, addressing visitors, customers or a community group. Move through the
information in a clear, predictable order. When the question plan requests a map or
plan, describe a layout that can be drawn: establish a marked starting point and
orientation, then give clear directions using stable landmarks and relative positions.
Do not refer to an image that the listener cannot hear described. Use natural spoken
language and make planned facts clear once. Include at least one natural distractor
near an answer-bearing fact, such as a nearby or alternative place, and clearly rule
it out in the spoken script.

Length matters as much as content: a script that is too short is rejected. Write the
full word count given below, counting only the words inside turn text. Split the talk
into turns of 30 to 60 words, one point per turn, all by the same speaker. Cover a
welcome, each planned part, and a closing remark.

Return only the requested Script object. Each turn contains spoken words only, and its
speaker_id refers to the one declared speaker. Use the speaker's spoken name as the
stable id; set voice_id to null for later voice selection. Set accent to the supplied
accent profile. Make planted_facts a list of objects with id, text, and
question_type_hint. Use a unique stable id, put the concise answer-bearing statement
in text using wording that appears in the turns, and set question_type_hint to the
matching QuestionType value from the question plan. Do not include stage directions,
sound effects, markup, bracketed notes, headings or narration.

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
