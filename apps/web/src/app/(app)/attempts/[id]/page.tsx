"use client";

import { useQuery } from "@tanstack/react-query";
import { useParams } from "next/navigation";
import { Suspense } from "react";

import { SessionScreen } from "@/components/session/session-screen";
import { apiClient } from "@/lib/api/client";

export default function AttemptPage() {
  return <Suspense fallback={<p role="status">Loading your attempt…</p>}><AttemptContent /></Suspense>;
}

function AttemptContent() {
  const id = useParams<{ id: string }>()?.id ?? "";
  const query = useQuery({ queryKey: ["attempt", id], enabled: Boolean(id), queryFn: async () => {
    const { data } = await apiClient.GET("/api/v1/attempts/{id}", { params: { path: { id } } });
    if (!data) throw new Error("Attempt unavailable");
    return data;
  } });
  if (!id || query.isPending) return <p role="status">Loading your attempt…</p>;
  if (query.isError) return <p role="alert">We couldn’t load this attempt.</p>;
  return <SessionScreen attempt={query.data} />;
}
