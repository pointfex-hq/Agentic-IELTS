import { Suspense } from "react";

import { ProgressDashboard, ProgressLoading } from "@/components/progress/progress-dashboard";

export default function ProgressPage() {
  return (
    <Suspense fallback={<ProgressLoading />}>
      <ProgressDashboard />
    </Suspense>
  );
}
