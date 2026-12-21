import type { Metadata } from "next";
import { FeedbackRoute } from "@/components/feedback/feedback-screen";
import { Suspense } from "react";

export const metadata: Metadata = { title: "Feedback" };

export default function FeedbackPage() { return <Suspense fallback={<p role="status">Loading feedback…</p>}><FeedbackRoute /></Suspense>; }
