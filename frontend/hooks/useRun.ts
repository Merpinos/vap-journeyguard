"use client";

import { useQuery } from "@tanstack/react-query";
import { jgApi } from "@/lib/api";

export function useRun(runId: string | null) {
  return useQuery({
    queryKey: ["simulation-run", runId],
    queryFn: () => jgApi.getRun(runId!),
    enabled: Boolean(runId),
    refetchInterval: 2500,
  });
}
