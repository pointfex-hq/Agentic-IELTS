import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { testFixture } from "@/mocks/fixtures";

import { CatalogList } from "../test-catalog";

describe("test catalog", () => {
  it("links each published test to its start page", () => {
    const markup = renderToStaticMarkup(<CatalogList tests={[testFixture, { ...testFixture, id: "b2", title: "Short practice", section_count: 1, question_types: ["mcq_single", "map_labelling"] }]} />);
    expect(markup).toContain("Everyday Listening Practice");
    expect(markup).toContain(`href="/tests/${testFixture.id}"`);
    expect(markup).toContain("4 sections");
    expect(markup).toContain("1 section<");
    expect(markup).toContain("Question types: Multiple choice (single answer), Map labelling");
    expect(markup).toContain('Open test <span class="sr-only">Short practice</span>');
  });

  it("says so when nothing is published", () => {
    expect(renderToStaticMarkup(<CatalogList tests={[]} />)).toContain("No tests are published yet.");
  });
});
