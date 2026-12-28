"use client";

import { useEffect, useRef, type ReactNode } from "react";

/** The review step before submitting. It works like the one in the Listening session. */
export function SubmitDialog({ unanswered, flagged, open, onOpenChange, showTrigger, submitting, error, onSubmit }: {
  /** Question numbers, ready to show. */
  unanswered: string[];
  flagged: string[];
  open: boolean;
  onOpenChange: (open: boolean) => void;
  showTrigger: boolean;
  submitting: boolean;
  error: ReactNode;
  onSubmit: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    // Next keeps a page alive but hidden after a navigation. A modal still open there blocks the next page.
    const dialog = dialogRef.current;
    return () => { if (dialog?.open) dialog.close(); };
  }, []);
  const review = () => {
    onOpenChange(true);
    dialogRef.current?.showModal();
    // Not the first button: a second press of Enter would submit the attempt.
    headingRef.current?.focus();
  };
  return <>
    {showTrigger && <button type="button" onClick={review} className="rounded bg-brand px-5 py-3 font-semibold text-white">Review and submit</button>}
    <dialog ref={dialogRef} aria-labelledby="review-heading" onClose={() => { if (!dialogRef.current?.open) onOpenChange(false); }} className="m-auto w-[calc(100%-2rem)] max-w-lg rounded-xl border border-line bg-surface p-5 text-ink backdrop:bg-ink/60">
      <h2 ref={headingRef} id="review-heading" tabIndex={-1} className="text-lg font-bold outline-none">Ready to submit?</h2>
      <p className="mt-2 text-muted">{unanswered.length ? `${unanswered.length} question(s) are unanswered: ${unanswered.join(", ")}.` : "All questions have an answer."}</p>
      {flagged.length > 0 && <p className="mt-1 text-muted">Flagged for review: {flagged.join(", ")}.</p>}
      {open && error && <div className="mt-3">{error}</div>}
      <div className="mt-4 flex flex-wrap gap-2"><button type="button" onClick={onSubmit} disabled={submitting} className="rounded bg-brand px-4 py-2 font-semibold text-white disabled:opacity-60">{submitting ? "Submitting…" : "Confirm submit"}</button><button type="button" onClick={() => dialogRef.current?.close()} className="rounded border border-line px-4 py-2">Back to answers</button></div>
    </dialog>
  </>;
}
