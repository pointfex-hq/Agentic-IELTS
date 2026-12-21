import type { Metadata } from "next";
import { Suspense } from "react";

import { CatalogHeading, TestCatalog } from "@/components/catalog/test-catalog";

export const metadata: Metadata = { title: "Listening tests" };

export default function TestsPage() {
  return <Suspense fallback={<CatalogHeading><p role="status" className="text-muted">Loading tests…</p></CatalogHeading>}><TestCatalog /></Suspense>;
}
