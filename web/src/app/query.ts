import { QueryClient } from "@tanstack/react-query";

import { ApiProblem } from "@/api/problem";

const MAX_RETRIES = 2;

/** On ne réessaie pas une erreur 4xx : la même demande échouerait de la même façon. */
export function shouldRetry(failureCount: number, error: unknown): boolean {
  if (error instanceof ApiProblem && error.status >= 400 && error.status < 500) {
    return false;
  }
  return failureCount < MAX_RETRIES;
}

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: shouldRetry, staleTime: 30_000 },
      mutations: { retry: false },
    },
  });
}
