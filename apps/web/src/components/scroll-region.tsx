import type { ReactNode } from "react";

/** A box that a wide table scrolls in, also with the arrow keys once it has focus. */
export function ScrollRegion({ label, className = "", children }: { label: string; className?: string; children: ReactNode }) {
  return (
    <div
      role="region"
      aria-label={label}
      tabIndex={0}
      className={"scroll-x focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-focus " + className}
    >
      {children}
    </div>
  );
}
