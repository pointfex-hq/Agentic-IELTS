import type { Metadata } from "next";
import { Suspense } from "react";

import { ResultsLoading, ResultsRoute } from "@/components/results/results-screen";

export const metadata: Metadata = { title: "Results" };

export default function ResultPage() {
  return (
    <Suspense fallback={<ResultsLoading />}>
      <ResultsRoute />
    </Suspense>
  );
}
