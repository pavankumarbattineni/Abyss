import { api, idempotent } from "@/lib/axios";
import type { Skill, SkillPage, SkillUpsertRequest } from "@/types";

class SkillService {
  /** One page of the user's skills, most recently updated first; `q` searches names and descriptions. */
  async getSkills(params: { q?: string; cursor?: string; limit?: number } = {}): Promise<SkillPage> {
    const { data } = await api.get<SkillPage>("/skills", { params });
    return data;
  }

  /** One skill with its instructions. */
  async getSkill(id: string): Promise<Skill> {
    const { data } = await api.get<Skill>(`/skills/${id}`);
    return data;
  }

  /** Creates the skill, or updates it when `payload.id` is set. */
  async saveSkill(payload: SkillUpsertRequest): Promise<Skill> {
    // Only a create needs a key: saving an existing skill is the same however often it's sent.
    const { data } = await api.post<Skill>("/skills", payload, payload.id ? undefined : idempotent());
    return data;
  }

  async deleteSkill(id: string): Promise<void> {
    await api.delete(`/skills/${id}`);
  }
}

export const skillService = new SkillService();
