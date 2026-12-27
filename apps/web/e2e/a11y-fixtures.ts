import type { components } from "../src/lib/api/schema";

type Schemas = components["schemas"];
type Group = Schemas["GroupPublic"];

export const attemptId = "a0000000-0000-4000-8000-000000000001";
export const testId = "a0000000-0000-4000-8000-000000000002";
const uuid = (kind: number, number: number) =>
  `a0000000-0000-4000-8${String(kind).padStart(3, "0")}-${String(number).padStart(12, "0")}`;
const questionId = (number: number) => uuid(1, number);

let nextNumber = 1;
/** A group with the next free question numbers, one per prompt. */
function group(type: Schemas["QuestionType"], prompts: Record<string, unknown>[], more: Partial<Group> = {}): Group {
  const questions = prompts.map((prompt) => {
    const number = nextNumber++;
    return { id: questionId(number), number, prompt, type };
  });
  return {
    id: uuid(2, questions[0].number), type, questions, instructions: "Complete the answers below.", allow_reuse: false,
    image_key: null, n_correct: null, options: null, template: null, word_limit: null, ...more,
  };
}

const gap = (number: number) => `{{Q:${questionId(number)}}}`;
const options = ["The garden room", "The lecture theatre", "The sports centre reception", "The car park behind the library"]
  .map((text, index) => ({ key: "ABCD"[index], text }));
const words = { max_words: 2, allow_number: true };

const groupsBySection: Group[][] = [
  [
    group("form_completion", [{ label: "Surname" }, { label: "Postcode" }], {
      word_limit: words,
      template: `## Booking form\nSurname: ${gap(1)}\n- Postcode: ${gap(2)}\n**Deposit:** 20 pounds`,
    }),
    group("table_completion", [{ label: "Tuesday activity" }, { label: "Friday price" }], {
      word_limit: words,
      template: `| Day | Activity | Meeting point | Starting time | Price |\n| --- | --- | --- | --- | --- |\n| Tuesday | ${gap(3)} | Main reception | 9.30 a.m. | 12 pounds |\n| Friday | Sailing | Harbour office | 2.15 p.m. | ${gap(4)} |`,
    }),
    group("short_answer", [{ label: "What must visitors bring with them on the first day of the course?" }], { word_limit: words }),
  ],
  [
    group("mcq_single", [{ stem: "Why was the opening of the new centre delayed?" }], { options }),
    group("mcq_multi", [{ stem: "Which TWO places are closed this week?" }, { stem: "Which TWO places are closed this week?" }], { options, n_correct: 2 }),
    group("matching", [{ item: "Pottery workshop" }, { item: "Evening talk" }], { options, instructions: "Where does each event take place?" }),
  ],
  [
    group("map_labelling", [{ item: "Ticket office", alt: "Map of the park with four lettered places" }, { item: "Café" }], { options, image_key: "a11y/map.svg" }),
    group("flow_chart_completion", [{ label: "Second step" }], { word_limit: words, template: `Collect the samples\n↓\nStore them in a ${gap(13)}\n↓\nWrite the report` }),
  ],
  [
    group("note_completion", [{ label: "Main material" }], { word_limit: words, template: `## Early bridges\n- built from ${gap(14)}` }),
    group("sentence_completion", [{ label: "The first survey was carried out in" }], { word_limit: words }),
  ],
];

const sections: Schemas["AttemptSection"][] = groupsBySection.map((groups, index) => ({
  section_no: index + 1, groups, deadline_at: null, started_at: null, instructions: "Listen and answer the questions.",
}));

export const practiceAttempt: Schemas["AttemptState"] = {
  id: attemptId, test_id: testId, module: "listening", mode: "practice", status: "in_progress", current_section: null, server_now: "2026-12-01T10:00:00Z", sections,
  answers: [{ question_id: questionId(1), response: { text: "Greenwood" }, saved_at: "2026-12-01T10:00:00Z" }],
};

/** An exam whose first section ends `secondsLeft` from now. */
export const runningExam = (secondsLeft: number): Schemas["AttemptState"] => ({
  ...practiceAttempt, mode: "exam", current_section: 1,
  sections: sections.map((section) => section.section_no > 1 ? section : {
    ...section, started_at: "2026-12-01T10:00:00Z", deadline_at: new Date(Date.now() + secondsLeft * 1000).toISOString(),
  }),
});

export const newExam: Schemas["AttemptState"] = { ...practiceAttempt, mode: "exam", answers: [] };

export const tests: Schemas["CatalogItem"][] = [
  { id: testId, title: "Community centre and bridges", module: "listening", section_count: 4, question_types: ["form_completion", "table_completion", "mcq_multi", "map_labelling"] },
  { id: uuid(3, 1), title: "Student services", module: "listening", section_count: 1, question_types: ["matching"] },
];
export const testDetail: Schemas["TestDetail"] = {
  ...tests[0], sections: sections.map(({ section_no, instructions }) => ({ section_no, instructions, n_questions: 10 })),
};

const quote = "the opening was put back because of the flood";
const reasons: Schemas["ReasonCode"][] = ["correct", "wrong", "blank", "spelling_near_miss", "exceeds_word_limit"];
const typeAccuracy: Schemas["TypeAccuracy"][] = [
  { question_type: "form_completion", attempted: 10, correct: 8 },
  { question_type: "mcq_multi", attempted: 10, correct: 5 },
  { question_type: "flow_chart_completion", attempted: 20, correct: 3 },
];
export const result: Schemas["Result"] = {
  module: "listening", raw_score: 16, accuracy_percent: 40, band_estimate: 5, label: "Estimated",
  section_scores: [1, 2, 3, 4].map((section_no) => ({ section_no, raw_score: 4 })), type_accuracy: typeAccuracy,
  questions: Array.from({ length: 40 }, (_, index) => {
    const reason_code = reasons[index % reasons.length];
    return {
      question_id: questionId(index + 1), reason_code, is_correct: reason_code === "correct", matched_answer: null,
      correct_answer: "the car park behind the library", evidence: { start_s: 4, end_s: 8, quote },
      response: reason_code === "blank" ? null : { text: "the sports centre reception" },
    };
  }),
};

export const feedback: Schemas["Feedback"] = {
  status: "pending",
  items: result.questions.filter(({ is_correct }) => !is_correct).map(({ question_id }, index) => ({
    question_id,
    explanation: index % 4 === 3 ? null : {
      error_tag: "distractor_trap", where_in_audio: "Around 00:04, when the guide talks about the flood.",
      why_wrong: "You wrote the first place you heard, but the speaker then corrected it.", tip: "Wait for the speaker to finish before you write.",
    },
  })),
};
export const transcript: Schemas["SectionTranscript"] = {
  section_no: 1,
  segments: [0, 4, 8, 12].map((start_s, index) => ({
    start_s, end_s: start_s + 4, speaker: "Guide", text: index === 1 ? `Well, ${quote}.` : "Welcome to the community centre, and thank you all for coming today.",
  })),
};

export const progress: Schemas["ProgressSummary"] = {
  error_tags: { distractor_trap: 12, spelling: 4, blank: 7 }, type_accuracy: typeAccuracy, recent_type_accuracy: typeAccuracy,
  weakest_types: ["flow_chart_completion"],
  history: [1, 2, 3].map((day) => ({ id: uuid(4, day), mode: "exam", raw_score: 10 + day * 4, band_estimate: 4.5 + day / 2, submitted_at: `2026-12-0${day}T10:00:00Z` })),
};
export const recommendations: Schemas["Recommendation"][] = [{
  question_type: "flow_chart_completion", question_types: ["flow_chart_completion"], reason: "weakest_type", section_no: 3, test_id: testId,
  tip: "Read every box before the audio starts.",
}];
