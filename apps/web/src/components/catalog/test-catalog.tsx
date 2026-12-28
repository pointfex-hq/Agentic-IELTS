"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";

import { questionTypeLabels } from "@/components/results/results-screen";
import { apiClient } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

type CatalogItem = components["schemas"]["CatalogItem"];

type Module = CatalogItem["module"];
type ExamType = NonNullable<CatalogItem["exam_type"]>;

const moduleLabels: Record<Module, string> = { listening: "Listening", reading: "Reading" };
export const examTypeLabels: Record<ExamType, string> = { academic: "Academic", general: "General Training" };

export function CatalogHeading({ module = "listening", children }: { module?: Module; children?: React.ReactNode }) {
  return <section aria-labelledby="catalog-heading" className="space-y-6">
    <header><p className="text-sm font-semibold text-brand">{moduleLabels[module]} practice</p><h1 id="catalog-heading" className="text-display text-ink">{moduleLabels[module]} tests</h1><p className="mt-2 text-muted">Choose a test, then pick exam or practice mode.</p></header>
    {children}
  </section>;
}

function FilterLinks({ label, options }: { label: string; options: { name: string; href: string; current: boolean }[] }) {
  return <nav aria-label={label} className="flex flex-wrap gap-2">{options.map(({ name, href, current }) => <Link key={href} href={href} scroll={false} aria-current={current ? "true" : undefined} className={"inline-flex min-h-11 items-center rounded-lg border px-4 text-sm font-semibold " + (current ? "border-brand bg-brand text-white" : "border-line bg-surface text-ink hover:text-brand-strong")}>{name}</Link>)}</nav>;
}

export function CatalogList({ tests }: { tests: CatalogItem[] }) {
  if (!tests.length) return <p role="status" className="rounded-xl bg-surface p-6 text-muted">No tests are published yet. Check back soon.</p>;
  return <ul className="grid gap-4 sm:grid-cols-2">{tests.map((test) => <li key={test.id} className="flex flex-col gap-3 rounded-2xl border border-line/30 bg-surface p-5">
    <h2 className="text-lg font-bold text-ink">{test.title}</h2>
    <p className="text-sm text-muted">{test.section_count} {test.module === "reading" ? "passage" : "section"}{test.section_count === 1 ? "" : "s"}</p>
    {test.question_types.length > 0 && <p className="text-sm text-muted">Question types: {test.question_types.map((type) => questionTypeLabels[type]).join(", ")}</p>}
    <Link href={`/tests/${encodeURIComponent(test.id)}`} className="mt-auto inline-flex w-fit items-center rounded-lg bg-brand px-4 min-h-11 text-sm font-semibold text-white hover:bg-brand-strong">Open test <span className="sr-only">{test.title}</span></Link>
  </li>)}</ul>;
}

export function TestCatalog() {
  // The filters live in the URL, so Back and a reload keep them.
  const params = useSearchParams();
  const selectedModule: Module = params?.get("module") === "reading" ? "reading" : "listening";
  const examType: ExamType = params?.get("exam_type") === "general" ? "general" : "academic";
  const filters = selectedModule === "reading" ? { module: selectedModule, exam_type: examType } : { module: selectedModule };
  const query = useQuery({ queryKey: ["tests", filters], queryFn: async () => {
    const { data } = await apiClient.GET("/api/v1/tests", { params: { query: filters } });
    if (!data) throw new Error("Tests unavailable");
    return data;
  } });
  return <CatalogHeading module={selectedModule}>
    <div className="space-y-3">
      <FilterLinks label="Module" options={[
        { name: moduleLabels.listening, href: "/tests", current: selectedModule === "listening" },
        { name: moduleLabels.reading, href: "/tests?module=reading", current: selectedModule === "reading" },
      ]} />
      {selectedModule === "reading" && <FilterLinks label="Exam type" options={(["academic", "general"] as const).map((type) => (
        { name: examTypeLabels[type], href: `/tests?module=reading&exam_type=${type}`, current: type === examType }
      ))} />}
    </div>
    {query.isPending ? <p role="status" className="text-muted">Loading tests…</p>
      : query.isError ? <div className="space-y-3"><p role="alert" className="text-ink">We couldn’t load the tests.</p><button type="button" onClick={() => void query.refetch()} disabled={query.isFetching} className="rounded-lg border border-line bg-surface px-4 py-2 text-sm font-semibold disabled:opacity-60">Try again</button></div>
      : <CatalogList tests={query.data} />}
  </CatalogHeading>;
}
