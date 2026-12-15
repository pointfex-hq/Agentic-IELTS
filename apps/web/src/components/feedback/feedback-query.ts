import { queryOptions } from "@tanstack/react-query";

import { apiClient } from "@/lib/api/client";

export const feedbackRetryDelay = (attempt: number) => Math.min(2_500 * 2 ** attempt, 20_000);

export function feedbackQueryOptions(attemptId: string, lang: "en" | "bn") {
  return queryOptions({
    queryKey: ["feedback", attemptId, lang],
    retry: 3,
    retryDelay: feedbackRetryDelay,
    refetchInterval: (query) => query.state.data?.status === "pending"
      ? feedbackRetryDelay(query.state.fetchFailureCount)
      : false,
    queryFn: async () => {
      const { data } = await apiClient.GET("/api/v1/attempts/{id}/feedback", { params: { path: { id: attemptId }, query: { lang } } });
      if (!data) throw new Error("Feedback unavailable");
      return data;
    },
  });
}
