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
