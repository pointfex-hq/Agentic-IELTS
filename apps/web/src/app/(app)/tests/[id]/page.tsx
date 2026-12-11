"use client";

import { useQuery } from "@tanstack/react-query";
import { useParams } from "next/navigation";
import { Suspense } from "react";

import { StartTest } from "@/components/session/start-test";
import { apiClient } from "@/lib/api/client";

export default function TestPage() {
  return <Suspense fallback={<p role="status">Loading test…</p>}><TestContent /></Suspense>;
}

function TestContent() {
  const id = useParams<{ id: string }>()?.id ?? "";
  const query = useQuery({ queryKey: ["test", id], enabled: Boolean(id), queryFn: async () => {
    const { data } = await apiClient.GET("/api/v1/tests/{id}", { params: { path: { id } } });
    if (!data) throw new Error("Test unavailable");
    return data;
  } });
  if (!id || query.isPending) return <p role="status">Loading test…</p>;
  if (query.isError) return <p role="alert">We couldn’t load this test.</p>;
  return <StartTest test={query.data} />;
}
