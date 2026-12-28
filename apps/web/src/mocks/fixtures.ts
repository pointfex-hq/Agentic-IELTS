import type { components } from "@/lib/api/schema";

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
