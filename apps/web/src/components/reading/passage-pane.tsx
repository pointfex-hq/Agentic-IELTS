"use client";

import { useSyncExternalStore, type Ref } from "react";

import { codePointRange } from "@/components/feedback/evidence";
import type { components } from "@/lib/api/schema";
import { PassageTools } from "./passage-tools";

type Highlight = Pick<components["schemas"]["TextEvidence"], "paragraph" | "start_char" | "end_char">;

function subscribeToPath(listener: () => void) {
  window.addEventListener("popstate", listener);
  return () => window.removeEventListener("popstate", listener);
}

/** `highlight` marks one span of one paragraph; `highlightRef` gets the marked element. */
export function PassagePane({ passage, highlight, highlightRef }: {
  passage: components["schemas"]["PassagePublic"] | null | undefined;
  highlight?: Highlight;
  highlightRef?: Ref<HTMLElement>;
}) {
  const pathname = useSyncExternalStore(subscribeToPath, () => window.location.pathname, () => "");
  const sessionPath = /^\/attempts\/([^/]+)\/?$/.exec(pathname);
  if (!passage) return <p role="alert">Passage unavailable.</p>;
  if (sessionPath && !highlight) return <PassageTools key={`${sessionPath[1]}:${passage.id}`} attemptId={sessionPath[1]} passage={passage} />;
  return <section aria-label="Passage" tabIndex={0} className="min-w-0 overflow-y-auto rounded border border-line p-4 focus-visible:outline-[3px] focus-visible:outline-offset-[3px] focus-visible:outline-focus min-[900px]:max-h-[70vh]">
    <h2 className="text-xl font-bold">{passage.title}</h2>
    {passage.texts.map((text, index) => <div key={index} className="mt-4 space-y-4">
      {text.heading && <h3 className="font-bold">{text.heading}</h3>}
      {text.paragraphs.map((paragraph) => paragraph.label === highlight?.paragraph
        ? <HighlightedParagraph key={paragraph.label} paragraph={paragraph} highlight={highlight} ref={highlightRef} />
        : <p key={paragraph.label}><strong className="mr-3">{paragraph.label}</strong>{paragraph.text}</p>)}
    </div>)}
  </section>;
}

/** The evidence paragraph. When the offsets do not fit its text, all of the text is marked. */
function HighlightedParagraph({ paragraph: { label, text }, highlight, ref }: {
  paragraph: components["schemas"]["Paragraph"];
  highlight: Highlight;
  ref?: Ref<HTMLElement>;
}) {
  const [start, end] = codePointRange(text, highlight.start_char, highlight.end_char) ?? [0, text.length];
  return <p aria-current="true">
    <strong className="mr-3">{label}</strong>
    {text.slice(0, start)}
    <mark ref={ref} className="scroll-my-16 bg-brand-soft text-ink underline decoration-brand decoration-2 underline-offset-4">{text.slice(start, end)}</mark>
    {text.slice(end)}
  </p>;
}
