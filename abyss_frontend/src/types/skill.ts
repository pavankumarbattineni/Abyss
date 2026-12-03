export interface Skill {
  id: string;
  name: string;
  /** When to use the skill -- every agent sees this. */
  description: string;
  /** What to do -- loaded by an agent only when the skill fits the task. */
  instructions: string;
  created_at: string;
  updated_at: string;
  /** How many agents the skill is assigned to. */
  agent_count: number;
}

/** One page of the Skills list (GET /skills), most recently updated first. */
export interface SkillPage {
  items: Skill[];
  /** Pass back as `cursor` for the next page; null on the last page. */
  next_cursor: string | null;
  /** How many skills match (the search, if any) in all. */
  total: number;
}

/**
 * Create (no id) or update (with id) -- the backend's POST /skills. With
 * agent_id (Agent Studio) the skill is also assigned to that agent only.
 */
export interface SkillUpsertRequest {
  id?: string;
  agent_id?: string;
  name: string;
  description: string;
  instructions: string;
}
