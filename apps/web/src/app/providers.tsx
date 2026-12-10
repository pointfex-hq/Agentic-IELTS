"use client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import { useState, type ReactNode } from "react";
import { ToastProvider } from "@/lib/toast";
const MockServiceWorker = dynamic(() => import("@/mocks/mock-worker"), { ssr: false });
let browserQueryClient: QueryClient | undefined;
function getQueryClient() { if (typeof window === "undefined") return new QueryClient(); browserQueryClient ??= new QueryClient({ defaultOptions: { queries: { retry: 1, staleTime: 30_000 } } }); return browserQueryClient; }
export function Providers({ children }: { children: ReactNode }) { const [queryClient] = useState(getQueryClient); return <QueryClientProvider client={queryClient}><ToastProvider>{process.env.NEXT_PUBLIC_API_MOCKING === "enabled" ? <MockServiceWorker /> : null}{children}</ToastProvider></QueryClientProvider>; }
