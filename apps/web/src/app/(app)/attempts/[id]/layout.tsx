import type { Metadata } from "next";
import type { ReactNode } from "react";

// The page is a client component, so its title is set here.
export const metadata: Metadata = { title: "Test session" };

export default function AttemptLayout({ children }: { children: ReactNode }) {
  return children;
}
