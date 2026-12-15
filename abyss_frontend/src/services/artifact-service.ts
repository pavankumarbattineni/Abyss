import { isAxiosError } from "axios";

import { api } from "@/lib/axios";
import type { SavedData } from "@/lib/code-preview";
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

  /** The stored picture of a version (a page or component); null when there's none of it. */
  async getThumbnail(id: string, version: number): Promise<Blob | null> {
    try {
      const { data } = await api.get<Blob>(`/artifacts/${id}/thumbnail`, { params: { version }, responseType: "blob" });
      return data;
    } catch (error) {
      if (isAxiosError(error) && error.response?.status === 404) return null;
      throw error;
    }
  }

  /** Stores the picture of the current version, made from its live preview. */
  async saveThumbnail(id: string, version: number, image: Blob): Promise<void> {
    await api.put(`/artifacts/${id}/thumbnail`, image, {
      params: { version },
      headers: { "Content-Type": image.type || "image/jpeg" },
    });
  }

  /** What a page or component has saved (its localStorage); {} when nothing. */
  async getData(id: string): Promise<SavedData> {
    const { data } = await api.get<SavedData>(`/artifacts/${id}/data`);
    return data;
  }

  /** Replaces what a page or component has saved ({} clears it). */
  async saveData(id: string, data: SavedData): Promise<void> {
    await api.put(`/artifacts/${id}/data`, data);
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

  /** The thread to open it in: its own, or a new one of its agent when that was deleted (created by this call, so only made when a message is sent). */
  async openInChat(id: string): Promise<string> {
    const { data } = await api.post<{ thread_id: string }>(`/artifacts/${id}/chat`);
    return data.thread_id;
  }
}

export const artifactService = new ArtifactService();
