import type { SaveStatus as Status } from "@/lib/session/autosave";

const text: Record<Status, string> = {
  saved: "Saved",
  saving: "Saving...",
  offline: "Offline, retrying",
  stopped: "Answers can no longer be saved.",
};

export function SaveStatus({ status }: { status: Status }) {
  return <p aria-live="polite" className="text-sm text-muted">{text[status]}</p>;
}
