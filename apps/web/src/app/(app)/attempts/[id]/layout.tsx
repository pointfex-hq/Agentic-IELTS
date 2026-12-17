import type { Metadata } from "next";
import type { ReactNode } from "react";

// The page is a client component, so its title is set here. The template is repeated for the
// result and feedback pages below, because a title without one would switch it off.
export const metadata: Metadata = { title: { default: "Test session", template: "%s | Agentic IELTS" } };

export default function AttemptLayout({ children }: { children: ReactNode }) {
  return children;
}
