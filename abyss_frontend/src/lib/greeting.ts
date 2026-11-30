/**
 * The greeting over a new chat: suited to the time of day and the weekday,
 * with the user's name (Settings → Personalization, else their display name).
 *
 * Every template carries ", {name}" so it reads well without a name too
 * ("Good morning, Pavan" / "Good morning"). The pick is deterministic for a
 * seed (the agent) and the hour, so it doesn't change while the page is open
 * but varies between agents, days and times.
 */

const BY_TIME: Record<"morning" | "afternoon" | "evening" | "night", string[]> = {
  morning: ["Good morning, {name}", "Morning, {name}. What's first today?"],
  afternoon: ["Good afternoon, {name}", "Afternoon, {name}. What are we working on?"],
  evening: ["Good evening, {name}", "Evening, {name}. What's on your mind?"],
  night: ["Still up, {name}?", "Burning the midnight oil, {name}?"],
};

const BY_DAY: Record<number, string[]> = {
  1: ["Happy Monday, {name}", "New week, {name}. Where do we start?"],
  5: ["Happy Friday, {name}"],
  6: ["Happy weekend, {name}", "Weekend project, {name}?"],
  0: ["Happy Sunday, {name}", "Weekend project, {name}?"],
};

const ANYTIME = [
  "What would you like to explore today, {name}?",
  "What can we figure out together, {name}?",
  "Ready when you are, {name}",
];

function partOfDay(hour: number): keyof typeof BY_TIME {
  if (hour >= 5 && hour < 12) return "morning";
  if (hour >= 12 && hour < 17) return "afternoon";
  if (hour >= 17 && hour < 22) return "evening";
  return "night";
}

function hash(text: string): number {
  let h = 0;
  for (let i = 0; i < text.length; i++) h = (h * 31 + text.charCodeAt(i)) | 0;
  return Math.abs(h);
}

/** The name to greet with: the Personalization name, else the display name's first word. */
export function greetingName(preferredName?: string | null, displayName?: string | null): string {
  return preferredName?.trim() || displayName?.trim().split(/\s+/)[0] || "";
}

export function chatGreeting(name: string, now: Date, seed = ""): string {
  const candidates = [...BY_TIME[partOfDay(now.getHours())], ...(BY_DAY[now.getDay()] ?? []), ...ANYTIME];
  const key = `${seed}|${now.toDateString()}|${now.getHours()}`;
  const template = candidates[hash(key) % candidates.length];
  return name ? template.replace("{name}", name) : template.replace(", {name}", "");
}
