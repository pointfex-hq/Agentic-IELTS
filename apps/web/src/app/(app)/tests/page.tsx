import { Suspense } from "react";

import { CatalogHeading, TestCatalog } from "@/components/catalog/test-catalog";

export default function TestsPage() {
  return <Suspense fallback={<CatalogHeading><p role="status" className="text-muted">Loading tests…</p></CatalogHeading>}><TestCatalog /></Suspense>;
}
