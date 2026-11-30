import { redirect } from "next/navigation";

// Memory (a static preview) became Personalization; old links land there.
export default function Page() {
  redirect("/settings/personalization");
}
