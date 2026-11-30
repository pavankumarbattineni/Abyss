"use client";

import { Heading } from "@/components/ui";
import { useHasMounted } from "@/hooks";
import { chatGreeting, greetingName } from "@/lib/greeting";
import { useAuth } from "@/providers";

/**
 * The heading over a new chat: a greeting for the time of day with the user's
 * name, which follows Personalization at once (it reads the shared ["me"]
 * user). Rendered after mount -- it depends on the browser's local time -- with
 * the same height reserved before, so nothing shifts.
 */
export function ChatGreeting({ agentId, agentName }: { agentId?: string; agentName?: string }) {
  const { user } = useAuth();
  const mounted = useHasMounted();
  const greeting = mounted ? chatGreeting(greetingName(user?.preferred_name, user?.username), new Date(), agentId) : "";

  return (
    <div className="flex flex-col gap-1">
      <Heading as="h2" size="lg" className="min-h-[1lh]">
        {greeting}
      </Heading>
      <p className="text-sm text-muted-foreground">
        Ask {agentName ?? "this agent"} a question or give it a task.
      </p>
    </div>
  );
}
