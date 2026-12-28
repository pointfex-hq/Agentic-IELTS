import { http, HttpResponse } from "msw";
import type { components } from "@/lib/api/schema";
import { progressFixture, readingFeedbackFixture, readingResultFixture, readingTestFixtures, testFixture, userFixture } from "./fixtures";
import { academicReadingFixture, generalReadingFixture } from "./reading-fixture";

const proxy = "*/api/proxy/api/v1";

type Schemas = components["schemas"];

// Catalog, detail and start for Reading (R-28). A request for another module or test falls
// through to the handlers below. The last started attempt is kept so its session page opens.
let startedReading: Schemas["AttemptState"] | undefined;
const readingStartHandlers = [
  http.get(`${proxy}/tests`, ({ request }) => {
    const query = new URL(request.url).searchParams;
    if (query.get("module") !== "reading") return;
    const examType = query.get("exam_type");
    return HttpResponse.json(readingTestFixtures
      .filter((test) => !examType || test.exam_type === examType)
      .map(({ id, title, module, exam_type, section_count, question_types }): Schemas["CatalogItem"] => (
        { id, title, module, exam_type, section_count, question_types }
      )));
  }),
  http.get(`${proxy}/tests/:id`, ({ params }) => {
    const test = readingTestFixtures.find(({ id }) => id === params.id);
    return test && HttpResponse.json(test);
  }),
  http.post(`${proxy}/attempts`, async ({ request }) => {
    const body = await request.clone().json() as Schemas["StartAttempt"];
    const test = readingTestFixtures.find(({ id }) => id === body.test_id);
    if (!test) return;
    const chosen = body.section_nos ?? [1, 2, 3];
    const fixture: Schemas["AttemptState"] = test.exam_type === "general" ? generalReadingFixture : academicReadingFixture;
    const now = Date.now();
    startedReading = {
      ...fixture,
      id: crypto.randomUUID(),
      test_id: test.id,
      mode: body.mode,
      current_section: chosen[0],
      server_now: new Date(now).toISOString(),
      deadline_at: body.mode === "exam" ? new Date(now + 3_600_000).toISOString() : null,
      sections: fixture.sections.filter(({ section_no }) => chosen.includes(section_no)),
    };
    return HttpResponse.json(startedReading, { status: 201 });
  }),
  http.get(`${proxy}/attempts/:id`, ({ params }) => startedReading?.id === params.id ? HttpResponse.json(startedReading) : undefined),
];

// Fixtures use values from docs/api/openapi.json examples and its generated schema.
export const handlers = [
  ...readingStartHandlers,
  http.get(`${proxy}/tests`, () => HttpResponse.json([testFixture])),
  http.get(`${proxy}/tests/:id`, ({ params }) => HttpResponse.json({ ...testFixture, id: String(params.id), sections: [] })),
  http.get(`${proxy}/auth/me`, () => HttpResponse.json(userFixture)),
  http.get(`${proxy}/me/progress`, () => HttpResponse.json(progressFixture)),
  http.post(`${proxy}/auth/login`, () => HttpResponse.json({})),
  http.post(`${proxy}/auth/register`, () => HttpResponse.json(userFixture)),
  // No stored session in mock mode: /login shows its form.
  http.post(`${proxy}/auth/refresh`, () => HttpResponse.json({ error: { code: "not_authenticated", message: "Sign in to continue." } }, { status: 401 })),
  // R-34: Reading result page.
  http.get(`${proxy}/attempts/:id/result`, () => HttpResponse.json(readingResultFixture)),
  // R-35: Reading feedback page.
  http.get(`${proxy}/attempts/:id`, ({ params }) => HttpResponse.json({ ...academicReadingFixture, id: String(params.id), status: "submitted" })),
  http.get(`${proxy}/attempts/:id/feedback`, () => HttpResponse.json(readingFeedbackFixture)),
];
