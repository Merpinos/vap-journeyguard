"use client";

import { useQuery } from "@tanstack/react-query";
import { jgApi } from "@/lib/api";

export function useDbSnapshot(runId: string | null) {
  return useQuery({
    queryKey: ["simulation-snapshot", runId],
    queryFn: () => jgApi.getDbSnapshot(runId!),
    enabled: Boolean(runId),
    refetchInterval: 2500,
  });
}
