import { useQuery } from "@tanstack/react-query";

import { traceService } from "@/services";
import type { TraceDetail } from "@/types";

/** One trace, with its spans; looked at again while LangSmith is still ingesting it. */
export function useTraceDetail(traceId: string | null) {
  return useQuery<TraceDetail>({
    queryKey: ["traces", "detail", traceId],
    queryFn: () => traceService.get(traceId as string),
    enabled: !!traceId,
    refetchInterval: (query) => (query.state.data && !query.state.data.complete ? 5000 : false),
  });
}
