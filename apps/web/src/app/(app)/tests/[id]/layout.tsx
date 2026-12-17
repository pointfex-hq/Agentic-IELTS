import type { Metadata } from "next";
import type { ReactNode } from "react";

// The page is a client component, so its title is set here.
export const metadata: Metadata = { title: "Start a test" };

export default function TestLayout({ children }: { children: ReactNode }) {
  return children;
}
