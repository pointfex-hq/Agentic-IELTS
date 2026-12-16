import { keepPreviousData, queryOptions } from "@tanstack/react-query";

import { apiClient } from "@/lib/api/client";
import type { components } from "@/lib/api/schema";

export type FeedbackLang = "en" | "bn";
type Feedback = components["schemas"]["Feedback"];

/** Delay before the next poll or retry: 2.5 s, doubling after each failed request, at most 20 s. */
export const feedbackRetryDelay = (attempt: number) => Math.min(2_500 * 2 ** attempt, 20_000);

/** Poll while explanations are still being written; stop once they are ready. */
export function feedbackPollDelay(data: Feedback | undefined, failures: number): number | false {
  return data?.status === "pending" ? feedbackRetryDelay(failures) : false;
}

export function feedbackQueryOptions(attemptId: string, lang: FeedbackLang) {
  return queryOptions({
    queryKey: ["feedback", attemptId, lang],
    retry: 3,
    retryDelay: feedbackRetryDelay,
    refetchInterval: (query) => feedbackPollDelay(query.state.data, query.state.fetchFailureCount),
    // Keep the other language's cards on screen while the new language loads.
    placeholderData: keepPreviousData,
    queryFn: async () => {
      const { data } = await apiClient.GET("/api/v1/attempts/{id}/feedback", {
        params: { path: { id: attemptId }, query: { lang } },
      });
      if (!data) throw new Error("Feedback unavailable");
      return data;
    },
  });
}
