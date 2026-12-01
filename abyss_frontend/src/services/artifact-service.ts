import { api } from "@/lib/axios";
import type { ArtifactContent, ArtifactDetail, ArtifactListQuery, ArtifactListResponse } from "@/types";

class ArtifactService {
  async getArtifacts(query: ArtifactListQuery = {}): Promise<ArtifactListResponse> {
    const { data } = await api.get<ArtifactListResponse>("/artifacts", { params: query });
    return data;
  }

  async getArtifact(id: string): Promise<ArtifactDetail> {
    const { data } = await api.get<ArtifactDetail>(`/artifacts/${id}`);
    return data;
  }

  /** One version's content; versions never change, so callers may cache it for good. */
  async getVersion(id: string, version: number): Promise<ArtifactContent> {
    const { data } = await api.get<ArtifactContent>(`/artifacts/${id}/versions/${version}`);
    return data;
  }

  async renameArtifact(id: string, title: string): Promise<ArtifactDetail> {
    const { data } = await api.patch<ArtifactDetail>(`/artifacts/${id}`, { title });
    return data;
  }

  /** Saves an earlier version again as the newest one. */
  async restoreVersion(id: string, version: number): Promise<ArtifactDetail> {
    const { data } = await api.post<ArtifactDetail>(`/artifacts/${id}/restore`, { version });
    return data;
  }

  async deleteArtifact(id: string): Promise<void> {
    await api.delete(`/artifacts/${id}`);
  }
}

export const artifactService = new ArtifactService();
