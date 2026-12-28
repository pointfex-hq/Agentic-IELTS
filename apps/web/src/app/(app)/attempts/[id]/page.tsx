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
  // The session reads the answers and the server time once, when it starts, so it must never start
  // from a cached attempt. The feedback page caches under ["attempt", id], hence the separate key.
  const query = useQuery({ queryKey: ["attempt-session", id], enabled: Boolean(id), staleTime: 0, gcTime: 0, queryFn: async () => {
    const { data } = await apiClient.GET("/api/v1/attempts/{id}", { params: { path: { id } } });
    if (!data) throw new Error("Attempt unavailable");
    return data;
  } });
  // Data first: a background refetch that fails must not close a running session.
  if (query.data) return <SessionScreen attempt={query.data} />;
  if (query.isError) return <p role="alert">We couldn’t load this attempt.</p>;
  return <p role="status">Loading your attempt…</p>;
}
