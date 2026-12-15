import { ChartColumnStacked, CodeXml, Gauge, KeyRound, Palette, Telescope, UserRound, UserRoundPen, type LucideIcon } from "lucide-react";

/**
 * The account's pages, in one place: the Settings tabs (settings-nav) and the
 * sidebar's account menu (layout/sidebar) both list them from here, so the two
 * can't drift apart.
 */
export interface AccountPage {
  href: string;
  label: string;
  icon: LucideIcon;
  /** Not built yet: listed with a "Soon" mark. */
  soon?: boolean;
  /** Another site: opens in a new tab. */
  external?: boolean;
}

/** Pages inside Settings: what you set once and change rarely. */
export const SETTINGS_PAGES: AccountPage[] = [
  { href: "/settings/profile", label: "Profile", icon: UserRound },
  { href: "/settings", label: "Appearance", icon: Palette },
  { href: "/settings/personalization", label: "Personalization", icon: UserRoundPen },
  { href: "/settings/provider-secrets", label: "Provider Keys", icon: KeyRound },
  { href: "/settings/api-keys", label: "API Keys", icon: CodeXml },
];

/** Usage is a report you come back to, not a setting: its own page, outside Settings. */
export const USAGE_PAGE: AccountPage = { href: "/usage", label: "Usage", icon: Gauge };

/** Every token used, by kind and by model: a report beside Usage. */
export const TOKEN_USAGE_PAGE: AccountPage = { href: "/usage/tokens", label: "Token usage", icon: ChartColumnStacked };

/** Explore AI: how AI works, its history, models and tools. Its own site, open to everyone. */
export const EXPLORE_PAGE: AccountPage = {
  href: "https://explore-ai-all-in-one.vercel.app/explore",
  label: "Explore AI",
  icon: Telescope,
  external: true,
};
