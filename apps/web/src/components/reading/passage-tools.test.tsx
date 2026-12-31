// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { academicReadingFixture } from "@/mocks/reading-fixture";
import { PassagePane } from "./passage-pane";

afterEach(() => { cleanup(); vi.restoreAllMocks(); window.getSelection()?.removeAllRanges(); });

function selectText(element: Element, start: number, end: number) {
  const node = element.firstChild!;
  const range = document.createRange();
  range.setStart(node, start);
  range.setEnd(node, end);
  const selection = window.getSelection()!;
  selection.removeAllRanges();
  selection.addRange(range);
}

describe("attempt-local passage tools", () => {
  it("toggles selected passage text with the button and keyboard shortcut without marking labels", () => {
    window.history.replaceState({}, "", "/attempts/r36-highlight");
    const passage = academicReadingFixture.sections[0].passage;
    const { container } = render(<PassagePane passage={passage} />);
    const text = container.querySelector('[data-passage-text="A"]')!;
    selectText(text, 0, 4);
    fireEvent.mouseDown(screen.getByRole("button", { name: "Toggle highlight" }));
    fireEvent.click(screen.getByRole("button", { name: "Toggle highlight" }));
    expect(text.querySelector("mark")?.textContent).toBe(passage.texts[0].paragraphs[0].text.slice(0, 4));
    expect(container.querySelector("strong mark")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Keyboard selection for paragraph A" }));
    const field = screen.getByRole("textbox", { name: "Select text in paragraph A" }) as HTMLTextAreaElement;
    field.setSelectionRange(0, 4);
    fireEvent.click(screen.getByRole("button", { name: "Apply keyboard highlight" }));
    expect(text.querySelector("mark")).toBeNull();
  });

  it("toggles a mouse-selected span when the selection is released", () => {
    window.history.replaceState({}, "", "/attempts/r36-mouse");
    const { container } = render(<PassagePane passage={academicReadingFixture.sections[0].passage} />);
    const text = container.querySelector('[data-passage-text="A"]')!;
    selectText(text, 0, 4);
    fireEvent.mouseUp(text);
    expect(text.querySelector("mark")?.textContent).toBe("When");
    selectText(text.querySelector("mark")!, 0, 4);
    fireEvent.mouseUp(text.querySelector("mark")!);
    expect(text.querySelector("mark")).toBeNull();
  });

  it("highlights text across paragraphs while preserving their labels", () => {
    window.history.replaceState({}, "", "/attempts/r36-multiple-paragraphs");
    const { container } = render(<PassagePane passage={academicReadingFixture.sections[0].passage} />);
    const first = container.querySelector('[data-passage-text="A"]')!;
    const second = container.querySelector('[data-passage-text="B"]')!;
    const range = document.createRange();
    range.setStart(first.firstChild!, 0);
    range.setEnd(second.firstChild!, 4);
    const selection = window.getSelection()!;
    selection.removeAllRanges();
    selection.addRange(range);
    fireEvent.mouseUp(second);
    expect(first.querySelector("mark")).toBeTruthy();
    expect(second.querySelector("mark")?.textContent).toBe("Half");
    expect(container.querySelector("strong mark")).toBeNull();
  });

  it("restores notes, text size and passage-specific highlights after switching and remounting", () => {
    window.history.replaceState({}, "", "/attempts/r36-persist");
    const first = academicReadingFixture.sections[0].passage;
    const second = academicReadingFixture.sections[1].passage;
    const { container, rerender, unmount } = render(<PassagePane key="first" passage={first} />);
    const text = container.querySelector('[data-passage-text="A"]')!;
    selectText(text, 0, 4);
    fireEvent.click(screen.getByRole("button", { name: "Toggle highlight" }));
    fireEvent.click(screen.getByText("Notes for this attempt"));
    fireEvent.change(screen.getByLabelText("Your notes"), { target: { value: "my note" } });
    fireEvent.click(screen.getByRole("button", { name: "Large text" }));
    expect(window.localStorage.getItem("agentic-ielts:reading-tools:r36-persist")).toContain("my note");
    expect(screen.getByRole("button", { name: "Large text" }).getAttribute("aria-pressed")).toBe("true");
    rerender(<PassagePane key="second" passage={second} />);
    fireEvent.click(screen.getByText("Notes for this attempt"));
    expect((screen.getByLabelText("Your notes") as HTMLTextAreaElement).value).toBe("my note");
    rerender(<PassagePane key="first" passage={first} />);
    expect(container.querySelector('[data-passage-text="A"] mark')).toBeTruthy();
    unmount();
    const again = render(<PassagePane passage={first} />);
    expect(again.container.querySelector('[data-passage-text="A"] mark')).toBeTruthy();
    expect(screen.getByRole("button", { name: "Large text" }).getAttribute("aria-pressed")).toBe("true");
  });

  it("isolates notes between attempts and remains usable when storage throws", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("blocked"); });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("blocked"); });
    window.history.replaceState({}, "", "/attempts/r36-blocked-a");
    const { unmount } = render(<PassagePane passage={academicReadingFixture.sections[0].passage} />);
    fireEvent.click(screen.getByText("Notes for this attempt"));
    fireEvent.change(screen.getByLabelText("Your notes"), { target: { value: "private" } });
    expect((screen.getByLabelText("Your notes") as HTMLTextAreaElement).value).toBe("private");
    expect(screen.getByRole("status").textContent).toContain("lost after reloading");
    unmount();
    window.history.replaceState({}, "", "/attempts/r36-blocked-b");
    render(<PassagePane passage={academicReadingFixture.sections[0].passage} />);
    fireEvent.click(screen.getByText("Notes for this attempt"));
    expect((screen.getByLabelText("Your notes") as HTMLTextAreaElement).value).toBe("");
  });

  it("switches the storage scope when browser history changes the attempt", () => {
    window.history.replaceState({}, "", "/attempts/r36-history-a");
    render(<PassagePane passage={academicReadingFixture.sections[0].passage} />);
    fireEvent.click(screen.getByText("Notes for this attempt"));
    fireEvent.change(screen.getByLabelText("Your notes"), { target: { value: "first attempt" } });
    window.history.replaceState({}, "", "/attempts/r36-history-b");
    fireEvent.popState(window);
    expect((screen.getByLabelText("Your notes") as HTMLTextAreaElement).value).toBe("");
  });

  it("does not replace feedback evidence highlighting with session tools", () => {
    window.history.replaceState({}, "", "/attempts/r36-feedback/feedback");
    const { container } = render(<PassagePane passage={academicReadingFixture.sections[0].passage} highlight={{ paragraph: "A", start_char: 0, end_char: 4 }} />);
    expect(screen.queryByRole("button", { name: "Toggle highlight" })).toBeNull();
    expect(container.querySelector("mark")).toBeTruthy();
  });
});
