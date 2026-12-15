import { queryOptions } from "@tanstack/react-query";

import { apiClient } from "@/lib/api/client";

export const progressQuery = queryOptions({
  queryKey: ["listening-progress"],
  staleTime: 0,
  gcTime: 0,
  retry: false,
  retryOnMount: false,
  queryFn: async ({ signal }) => {
    const { data } = await apiClient.GET("/api/v1/me/progress", { signal });
    if (!data) throw new Error("Progress is unavailable.");
    return data;
  },
});

export const recommendationsQuery = queryOptions({
  queryKey: ["listening-recommendations"],
  staleTime: 0,
  gcTime: 0,
  retry: false,
  retryOnMount: false,
  queryFn: async ({ signal }) => {
    const { data, response } = await apiClient.GET("/api/v1/me/recommendations", { signal });
    if (response.status === 404 || response.status === 501) return [];
    if (!data) throw new Error("Recommendations are unavailable.");
    return data;
  },
});
