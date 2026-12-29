import { queryOptions } from "@tanstack/react-query";

import { apiClient } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

export type ProgressModule = components["schemas"]["CatalogItem"]["module"];

export const progressQuery = (module: ProgressModule) => queryOptions({
  queryKey: ["progress", module],
  staleTime: 0,
  gcTime: 0,
  retry: false,
  retryOnMount: false,
  queryFn: async ({ signal }) => {
    const { data } = await apiClient.GET("/api/v1/me/progress", { params: { query: { module } }, signal });
    if (!data) throw new Error("Progress is unavailable.");
    return data;
  },
});

export const recommendationsQuery = (module: ProgressModule) => queryOptions({
  queryKey: ["recommendations", module],
  staleTime: 0,
  gcTime: 0,
  retry: false,
  retryOnMount: false,
  queryFn: async ({ signal }) => {
    const { data, response } = await apiClient.GET("/api/v1/me/recommendations", { params: { query: { module } }, signal });
    if (response.status === 404 || response.status === 501) return [];
    if (!data) throw new Error("Recommendations are unavailable.");
    return data;
  },
});
