export interface LoginResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
}

export interface RefreshTokenRequest {
  refresh_token: string;
}

/** low = the model's lowest level; medium = the default; high = the provider's high. */
export type ReasoningEffort = "low" | "medium" | "high";

export interface User {
  id: string;
  username: string;
  email: string;
  /** Reasoning effort for all agents and chats (on models that support it). */
  reasoning_effort: ReasoningEffort;
  /** The model all of this user's agents and chats use; null = Default. */
  llm_model_id: string | null;
  /** Personalization: what agents call the user (null: not set). */
  preferred_name: string | null;
  /** Personalization: what the user does, in their words (null: not set). */
  about: string | null;
  created_at: string;
}

/** Partial update: only the fields sent change. */
export interface UpdateSettingsRequest {
  reasoning_effort?: ReasoningEffort;
  /** "default" or a provider_models id -- the model for all agents and chats. */
  llm_model_id?: string;
  /** Personalization; "" clears it. */
  preferred_name?: string;
  about?: string;
}
