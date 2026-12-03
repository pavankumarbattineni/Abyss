/**
 * Skill limits -- the same values the backend enforces (abyss_backend/constants.py
 * SKILL_* and schemas/skill.py), so the form catches a problem before the API does.
 */
export const SKILL_LIMITS = {
  name: 64,
  description: 1_024,
  instructionsMin: 1_024,
  instructions: 32_000,
} as const;

/** Letters, digits, spaces, hyphens and underscores, starting with a letter or digit. */
export const SKILL_NAME_PATTERN = /^[A-Za-z0-9][A-Za-z0-9 _-]*$/;

/** Every skills query starts with this key, so invalidating it refreshes them all. */
export const SKILLS_QUERY_KEY = ["skills"] as const;

export const skillKeys = {
  /** The Skills list (pages), for a search ("" = all). */
  list: (search: string) => [...SKILLS_QUERY_KEY, "list", search] as const,
  /** One skill with its instructions. */
  detail: (id: string) => [...SKILLS_QUERY_KEY, "detail", id] as const,
};

/** Skills per page: the library has no size limit, so lists load as they scroll. */
export const SKILLS_PAGE_SIZE = 10;
