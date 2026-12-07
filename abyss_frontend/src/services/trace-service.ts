import { api } from "@/lib/axios";
import type {
  TraceDetail,
  TraceListQuery,
  TraceListResponse,
  TraceStats,
  TraceSyncResponse,
  TraceThreadDetail,
  TraceThreadListResponse,
} from "@/types";

class TraceService {
  async list(query: TraceListQuery): Promise<TraceListResponse> {
    const { data } = await api.get<TraceListResponse>("/traces", { params: query });
    return data;
  }

  async stats(days: number): Promise<TraceStats> {
    const { data } = await api.get<TraceStats>("/traces/stats", { params: { days } });
    return data;
  }

  /** Conversations with traces in the period, most recently active first. */
  async threads(query: Omit<TraceListQuery, "kind">): Promise<TraceThreadListResponse> {
    const { data } = await api.get<TraceThreadListResponse>("/traces/threads", { params: query });
    return data;
  }

  /** One conversation's traces, oldest first, with its summary. */
  async thread(threadId: string): Promise<TraceThreadDetail> {
    const { data } = await api.get<TraceThreadDetail>(`/traces/threads/${threadId}`);
    return data;
  }

  async get(traceId: string): Promise<TraceDetail> {
    const { data } = await api.get<TraceDetail>(`/traces/${traceId}`);
    return data;
  }

  /** Pull missing/incomplete traces from LangSmith. */
  async sync(): Promise<TraceSyncResponse> {
    const { data } = await api.post<TraceSyncResponse>("/traces/sync");
    return data;
  }
}

export const traceService = new TraceService();
