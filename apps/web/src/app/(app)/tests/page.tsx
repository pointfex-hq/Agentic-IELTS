import type { Metadata } from "next";
import { connection } from "next/server";
import { Suspense } from "react";

import { CatalogHeading, TestCatalog } from "@/components/catalog/test-catalog";

export async function generateMetadata({ searchParams }: PageProps<"/tests">): Promise<Metadata> {
  return { title: (await searchParams).module === "reading" ? "Reading tests" : "Listening tests" };
}

// Tells Next.js that the title, which depends on the URL, may be rendered per request.
async function DynamicTitle() {
  await connection();
  return null;
}

export default function TestsPage() {
  return <><Suspense><DynamicTitle /></Suspense><Suspense fallback={<CatalogHeading><p role="status" className="text-muted">Loading tests…</p></CatalogHeading>}><TestCatalog /></Suspense></>;
}
