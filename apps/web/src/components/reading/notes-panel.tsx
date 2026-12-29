"use client";

export function NotesPanel({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  return <details className="rounded border border-line p-3">
    <summary className="flex min-h-11 cursor-pointer items-center font-semibold">Notes for this attempt</summary>
    <label className="mt-3 block" htmlFor="reading-attempt-notes">Your notes</label>
    <textarea id="reading-attempt-notes" value={value} onChange={(event) => onChange(event.currentTarget.value)}
      className="mt-2 min-h-24 w-full rounded border border-line bg-surface p-2 text-ink" />
  </details>;
}
