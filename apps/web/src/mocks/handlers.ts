import { http, HttpResponse } from "msw";
import { progressFixture, readingResultFixture, testFixture, userFixture } from "./fixtures";

const proxy = "*/api/proxy/api/v1";

// Fixtures use values from docs/api/openapi.json examples and its generated schema.
export const handlers = [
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
];
