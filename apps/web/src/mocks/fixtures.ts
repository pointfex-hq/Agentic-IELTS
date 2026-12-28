import type { components } from "@/lib/api/schema";

import { academicReadingFixture } from "./reading-fixture";

export const testFixture = {
  id: "d3bbf9da-17b3-4f2d-a1e8-7fcb29d3c5ea",
  title: "Everyday Listening Practice",
  module: "listening",
  section_count: 4,
  question_types: ["form_completion"],
} satisfies components["schemas"]["CatalogItem"];

export const userFixture = {
  id: "8dd0fe6d-319d-4e15-8d63-c9cc5ccf9d2c",
  email: "learner@example.com",
  display_name: "Practice learner",
  role: "learner",
} satisfies components["schemas"]["User"];

export const progressFixture = {
  error_tags: {},
  history: [],
  recent_type_accuracy: [],
  type_accuracy: [],
  weakest_types: [],
} satisfies components["schemas"]["ProgressSummary"];

type Schemas = components["schemas"];

const readingSection = (section_no: number, title: string, n_questions: number, question_types: Schemas["QuestionType"][]) => (
  { section_no, title, n_questions, question_types, instructions: `Read passage ${section_no} and answer its questions.` }
) satisfies Schemas["SectionInfo"];

/** Reading tests with their passages. The catalog mock leaves `sections` out. */
export const readingTestFixtures = [
  {
    id: "5c1e7a52-6f0b-4b57-9d35-28a1c0de0001",
    title: "Academic Reading Practice",
    module: "reading",
    exam_type: "academic",
    section_count: 3,
    question_types: ["matching_headings", "mcq_single", "true_false_not_given"],
    sections: [
      readingSection(1, "A small trial on a coastal roof", 13, ["matching_headings", "true_false_not_given"]),
      readingSection(2, "Reusing heat at the Larch Street bakery", 13, ["mcq_single"]),
      readingSection(3, "When has a tidal channel moved?", 14, ["matching_headings", "mcq_single"]),
    ],
  },
  {
    id: "5c1e7a52-6f0b-4b57-9d35-28a1c0de0002",
    title: "General Training Reading Practice",
    module: "reading",
    exam_type: "general",
    section_count: 3,
    question_types: ["matching_information", "sentence_completion"],
    sections: [
      readingSection(1, "Services around Harbour Square", 13, ["matching_information"]),
      readingSection(2, "A shift in the museum print studio", 13, ["sentence_completion"]),
      readingSection(3, "What a repair workshop counts", 14, ["matching_information", "sentence_completion"]),
    ],
  },
] satisfies Schemas["TestDetail"][];

// R-34: the result of the Academic Reading fixture. Every fourth question is missed: 30 / 40.
const readingRows = academicReadingFixture.sections.flatMap(({ section_no, groups }) =>
  groups.flatMap(({ type, options, questions }) => questions.map(({ id }) => ({ id, section_no, type, options }))),
).map((row, index) => ({ ...row, is_correct: index % 4 !== 3 }));

export const readingResultFixture = {
  module: "reading",
  exam_type: "academic",
  raw_score: 30,
  accuracy_percent: 75,
  band_estimate: 7,
  label: "Estimated",
  section_scores: academicReadingFixture.sections.map(({ section_no }) => ({
    section_no,
    raw_score: readingRows.filter((row) => row.section_no === section_no && row.is_correct).length,
  })),
  type_accuracy: [...new Set(readingRows.map(({ type }) => type))].map((question_type) => {
    const rows = readingRows.filter(({ type }) => type === question_type);
    return { question_type, attempted: rows.length, correct: rows.filter(({ is_correct }) => is_correct).length };
  }),
  questions: readingRows.map(({ id, options, is_correct }) => {
    const key = options?.at(-1)?.key;
    const wrongKey = options?.[0]?.key;
    return {
      question_id: id,
      is_correct,
      reason_code: is_correct ? "correct" : "wrong",
      matched_answer: null,
      correct_answer: key ?? "moss",
      response: key && wrongKey ? { choice: is_correct ? key : wrongKey } : { text: is_correct ? "moss" : "tiles" },
      evidence: { paragraph: "A", start_char: 0, end_char: 4, quote: "When", role: key === "NOT_GIVEN" ? "anchor" : "supports" },
    };
  }),
} satisfies components["schemas"]["Result"];

// R-35: explanations for the wrong answers of the Reading result above.
export const readingFeedbackFixture = {
  status: "ready",
  items: readingResultFixture.questions.filter(({ is_correct }) => !is_correct).map(({ question_id, correct_answer }) => ({
    question_id,
    explanation: {
      error_tag: correct_answer === "NOT_GIVEN" ? "tfng_confusion" : "paraphrase_miss",
      why_wrong: "Your answer does not match what the passage says.",
      where_in_passage: "Read the first sentence of paragraph A again.",
      tip: "Find the sentence with the same meaning, then compare the two word by word.",
    },
  })),
} satisfies components["schemas"]["Feedback"];
