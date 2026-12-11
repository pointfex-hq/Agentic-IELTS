"use client";

import Image from "next/image";
import { useState } from "react";

import type { QuestionType } from "../types";

import { assetUrl } from "./assets";
import { ChoiceSelectionGroup } from "./selection-group";
import type { ChoiceRendererProps } from "./types";

const imageLabels: Partial<Record<QuestionType, string>> = {
  map_labelling: "Map",
  plan_labelling: "Plan",
  diagram_labelling: "Diagram",
};

function ZoomableImage({ src, alt, id }: { src: string; alt: string; id: string }) {
  const [zoomed, setZoomed] = useState(false);
  const [failed, setFailed] = useState(false);

  if (failed) return <p role="status" className="text-sm text-muted">Image unavailable.</p>;

  return (
    <figure className="min-w-0 overflow-hidden rounded-xl border border-line/30 bg-surface">
      <div className="flex justify-end border-b border-line/20 p-2">
        <button
          type="button"
          aria-controls={id}
          aria-pressed={zoomed}
          className="min-h-11 rounded-md border border-line px-3 text-sm font-semibold text-ink hover:border-brand aria-pressed:bg-brand-soft"
          onClick={() => setZoomed((current) => !current)}
        >
          2× zoom
        </button>
      </div>
      <div
        id={id}
        role="region"
        aria-label="Labelling image"
        tabIndex={zoomed ? 0 : undefined}
        className="max-h-[32rem] overflow-auto focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-focus"
      >
        <div className={"relative aspect-[4/3] " + (zoomed ? "w-[200%]" : "w-full")}>
          <Image src={src} alt={alt} className="object-contain" fill unoptimized onError={() => setFailed(true)} />
        </div>
      </div>
    </figure>
  );
}

export function Labelling(props: ChoiceRendererProps) {
  const { group } = props;
  const typeLabel = imageLabels[group.type] ?? "Image";
  const { alt, item } = group.questions[0]?.prompt ?? {};
  const description = typeof alt === "string" && alt.trim() ? alt
    : typeof item === "string" && item.trim() ? typeLabel + " for labelling: " + item
    : typeLabel + " for labelling";
  const src = assetUrl(group.image_key);

  return (
    <section className="min-w-0 space-y-4" aria-label={typeLabel + " labelling"}>
      {src
        ? <ZoomableImage key={src} src={src} alt={description} id={"image-" + group.id} />
        : <p role="status" className="text-sm text-muted">Image unavailable.</p>}
      <ChoiceSelectionGroup {...props} />
    </section>
  );
}
