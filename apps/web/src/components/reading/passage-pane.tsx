import type { components } from "@/lib/api/schema";

export function PassagePane({ passage }: { passage: components["schemas"]["PassagePublic"] | null | undefined }) {
  if (!passage) return <p role="alert">Passage unavailable.</p>;
  return <section aria-label="Passage" tabIndex={0} className="min-w-0 overflow-y-auto rounded border border-line p-4 focus-visible:outline-[3px] focus-visible:outline-offset-[3px] focus-visible:outline-focus min-[900px]:max-h-[70vh]">
    <h2 className="text-xl font-bold">{passage.title}</h2>
    {passage.texts.map((text, index) => <div key={index} className="mt-4 space-y-4">
      {text.heading && <h3 className="font-bold">{text.heading}</h3>}
      {text.paragraphs.map((paragraph) => <p key={paragraph.label}><strong className="mr-3">{paragraph.label}</strong>{paragraph.text}</p>)}
    </div>)}
  </section>;
}
