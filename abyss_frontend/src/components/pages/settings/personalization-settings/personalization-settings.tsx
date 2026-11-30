"use client";

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Info } from "lucide-react";
import { toast } from "sonner";

import { CharacterCount } from "@/components/shared/character-count";
import { PageHeader } from "@/components/shared/page-header";
import { Button, Card, FormError, Input, Label, Skeleton, Textarea } from "@/components/ui";
import { getApiErrorMessage } from "@/lib/utils";
import { useAuth } from "@/providers";
import { authService } from "@/services";
import type { User } from "@/types";

const NAME_MAX = 50;
const ABOUT_MAX = 400;

/** The text as the server saves it: runs of spaces and newlines collapsed. */
const tidy = (text: string) => text.split(/\s+/).filter(Boolean).join(" ");

/**
 * Settings → Personalization: what agents call the user and what they do.
 * Every agent's main prompt carries it (abyss_agents/prompts.about_the_user),
 * and the chat greets the user by that name. Saving updates the shared ["me"]
 * user, so every open chat shows the change at once.
 */
export const PersonalizationSettingsPage = () => {
  const { user } = useAuth();
  return (
    <div className="flex flex-col gap-5">
      <PageHeader
        title="Personalization"
        description="Tell Abyss about you. Every agent uses this to address you and tailor its answers, from your next message."
      />
      {/* Keyed by the saved values: the form starts again from them after a save elsewhere. */}
      {user ? (
        <PersonalizationForm key={`${user.preferred_name}|${user.about}`} user={user} />
      ) : (
        <Card className="flex flex-col gap-4 p-5">
          <Skeleton className="h-9 w-full max-w-sm" />
          <Skeleton className="h-24 w-full" />
        </Card>
      )}
    </div>
  );
};

function PersonalizationForm({ user }: { user: User }) {
  const queryClient = useQueryClient();
  const [name, setName] = useState<string>(user.preferred_name ?? "");
  const [about, setAbout] = useState<string>(user.about ?? "");
  const [error, setError] = useState<string>("");
  const changed = tidy(name) !== (user.preferred_name ?? "") || tidy(about) !== (user.about ?? "");

  const { mutate: save, isPending } = useMutation({
    mutationFn: () => authService.updateSettings({ preferred_name: tidy(name), about: tidy(about) }),
    onSuccess: (updated) => {
      queryClient.setQueryData<User>(["me"], updated);
      toast.success("Personalization saved");
    },
    onError: (err) => setError(getApiErrorMessage(err, "Couldn't save your personalization. Try again.")),
  });

  return (
    <Card className="p-5">
      <form
        className="flex flex-col gap-5"
        onSubmit={(event) => {
          event.preventDefault();
          if (changed) save();
        }}
      >
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="preferred-name">What should Abyss call you?</Label>
          <Input
            id="preferred-name"
            value={name}
            maxLength={NAME_MAX}
            autoComplete="nickname"
            placeholder={user.username?.split(" ")[0] || "Your name"}
            aria-describedby="preferred-name-hint preferred-name-count"
            onChange={(event) => {
              setName(event.target.value);
              setError("");
            }}
            className="max-w-sm"
          />
          <div className="flex items-start justify-between gap-3 max-w-sm">
            <p id="preferred-name-hint" className="text-xs text-muted-foreground">
              Leave empty to use your display name from Profile.
            </p>
            <CharacterCount id="preferred-name-count" value={name} max={NAME_MAX} />
          </div>
        </div>

        <div className="flex flex-col gap-1.5">
          <Label htmlFor="about">What do you do?</Label>
          <Textarea
            id="about"
            value={about}
            maxLength={ABOUT_MAX}
            rows={4}
            placeholder="e.g. Backend engineer at a fintech startup, learning system design and LLM agents."
            aria-describedby="about-hint about-count"
            onChange={(event) => {
              setAbout(event.target.value);
              setError("");
            }}
          />
          <div className="flex items-start justify-between gap-3">
            <p id="about-hint" className="text-xs text-muted-foreground">
              Your role, field or current focus. Agents use it to pitch depth and examples, never to change the
              topic.
            </p>
            <CharacterCount id="about-count" value={about} max={ABOUT_MAX} />
          </div>
        </div>

        <FormError message={error} />

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border-soft pt-4">
          <p className="flex items-start gap-1.5 text-xs text-muted-foreground">
            <Info className="mt-px size-3.5 shrink-0" aria-hidden="true" />
            Sent to the model with your messages. Leave both empty to turn personalization off.
          </p>
          <Button type="submit" loading={isPending} disabled={!changed || isPending}>
            Save changes
          </Button>
        </div>
      </form>
    </Card>
  );
}
