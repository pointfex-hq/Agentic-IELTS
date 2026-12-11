import { queryOptions } from "@tanstack/react-query";

import { apiClient } from "@/lib/api/client";

export function resultQueryOptions(attemptId: string) {
  return queryOptions({
    queryKey: ["listening-result", attemptId],
    retry: false,
    retryOnMount: false,
    queryFn: async ({ signal }) => {
      const { data, error, response } = await apiClient.GET(
        "/api/v1/attempts/{id}/result",
        { params: { path: { id: attemptId } }, signal },
      );

      if (response.status === 409 && error?.error?.code === "attempt_not_submitted") {
        return null;
      }
      if (!data) {
        throw new Error("The results request failed.");
      }
      return data;
    },
  });
}
