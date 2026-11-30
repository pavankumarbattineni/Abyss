import type { Metadata } from "next";
import { PersonalizationSettingsPage } from "@/components/pages/settings";

export const metadata: Metadata = {
  title: "Personalization",
};

const Page = () => <PersonalizationSettingsPage />;

export default Page;
