"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";

import { questionTypeLabels } from "@/components/results/results-screen";
import { apiClient } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

type CatalogItem = components["schemas"]["CatalogItem"];

export function CatalogHeading({ children }: { children?: React.ReactNode }) {
  return <section aria-labelledby="catalog-heading" className="space-y-6">
    <header><p className="text-sm font-semibold text-brand">Listening practice</p><h1 id="catalog-heading" className="text-display text-ink">Listening tests</h1><p className="mt-2 text-muted">Choose a test, then pick exam or practice mode.</p></header>
    {children}
  </section>;
}

export function CatalogList({ tests }: { tests: CatalogItem[] }) {
  if (!tests.length) return <p role="status" className="rounded-xl bg-surface p-6 text-muted">No tests are published yet. Check back soon.</p>;
  return <ul className="grid gap-4 sm:grid-cols-2">{tests.map((test) => <li key={test.id} className="flex flex-col gap-3 rounded-2xl border border-line/30 bg-surface p-5">
    <h2 className="text-lg font-bold text-ink">{test.title}</h2>
    <p className="text-sm text-muted">{test.section_count} {test.section_count === 1 ? "section" : "sections"}</p>
    {test.question_types.length > 0 && <p className="text-sm text-muted">Question types: {test.question_types.map((type) => questionTypeLabels[type]).join(", ")}</p>}
    <Link href={`/tests/${encodeURIComponent(test.id)}`} className="mt-auto inline-flex w-fit items-center rounded-lg bg-brand px-4 min-h-11 text-sm font-semibold text-white hover:bg-brand-strong">Open test <span className="sr-only">{test.title}</span></Link>
  </li>)}</ul>;
}

export function TestCatalog() {
  const query = useQuery({ queryKey: ["tests"], queryFn: async () => {
    const { data } = await apiClient.GET("/api/v1/tests");
    if (!data) throw new Error("Tests unavailable");
    return data;
  } });
  return <CatalogHeading>
    {query.isPending ? <p role="status" className="text-muted">Loading tests…</p>
      : query.isError ? <div className="space-y-3"><p role="alert" className="text-ink">We couldn’t load the tests.</p><button type="button" onClick={() => void query.refetch()} disabled={query.isFetching} className="rounded-lg border border-line bg-surface px-4 py-2 text-sm font-semibold disabled:opacity-60">Try again</button></div>
      : <CatalogList tests={query.data} />}
  </CatalogHeading>;
}
