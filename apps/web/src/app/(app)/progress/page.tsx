import type { Metadata } from "next";
import { Suspense } from "react";

import { ProgressDashboard, ProgressLoading } from "@/components/progress/progress-dashboard";

export const metadata: Metadata = { title: "Progress" };

export default function ProgressPage() {
  return (
    <Suspense fallback={<ProgressLoading />}>
      <ProgressDashboard />
    </Suspense>
  );
}
