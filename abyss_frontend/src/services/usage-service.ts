import { api } from "@/lib/axios";
import type { TokenUsageResponse, UsageRunsQuery, UsageRunsResponse, UsageSummary } from "@/types";

class UsageService {
  async getSummary(): Promise<UsageSummary> {
    const { data } = await api.get<UsageSummary>("/usage/summary");
    return data;
  }

  /** Tokens by category, per day and per model; days omitted = all time. */
  async getTokens(query: { days?: number; model?: string }): Promise<TokenUsageResponse> {
    const { data } = await api.get<TokenUsageResponse>("/usage/tokens", { params: query });
    return data;
  }

  async getRuns(query: UsageRunsQuery): Promise<UsageRunsResponse> {
    const { data } = await api.get<UsageRunsResponse>("/usage/runs", { params: query });
    return data;
  }

  async downloadRuns(query: Omit<UsageRunsQuery, "cursor" | "limit">): Promise<Blob> {
    const { data } = await api.get<Blob>("/usage/runs", {
      params: { ...query, is_download: true },
      responseType: "blob",
    });
    return data;
  }
}

export const usageService = new UsageService();
