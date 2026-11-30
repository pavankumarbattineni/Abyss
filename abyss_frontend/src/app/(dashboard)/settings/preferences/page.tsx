import { redirect } from "next/navigation";

// Preferences held only the "Show agent thinking" toggle, replaced by the
// reasoning effort under the chat's model picker; old links land in Settings.
export default function Page() {
  redirect("/settings");
}
