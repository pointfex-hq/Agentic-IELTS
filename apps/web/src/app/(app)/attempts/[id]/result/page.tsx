import { Suspense } from "react";

import { ResultsLoading, ResultsRoute } from "@/components/results/results-screen";

export default function ResultPage() {
  return (
    <Suspense fallback={<ResultsLoading />}>
      <ResultsRoute />
    </Suspense>
  );
}
