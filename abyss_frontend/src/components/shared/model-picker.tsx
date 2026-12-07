"use client";

import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import {
  Select,
  SelectContent,
  SelectItem,
  SelectSeparator,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import { cn, getApiErrorMessage } from "@/lib/utils";
import { useAuth } from "@/providers";
import { authService, modelService } from "@/services";
import type { LlmCredential, ModelCatalogProvider, ReasoningEffort, UpdateSettingsRequest, User } from "@/types";

const DEFAULT_MODEL_ID = "default";

const EFFORTS: { value: ReasoningEffort; label: string; hint: string }[] = [
  { value: "low", label: "Low", hint: "Low: the model's lowest effort. Fastest and cheapest" },
  { value: "medium", label: "Medium", hint: "Medium: the default, for most tasks" },
  { value: "high", label: "High", hint: "High: thinks longest. For complex tasks; slower and costlier" },
];

/** A settings change: what is sent, and what the chat shows meanwhile. */
interface SettingChange {
  request: UpdateSettingsRequest;
  shown: Partial<User>;
}

interface PickerModel {
  id: string;
  name: string;
  provider: string;
  /** The user has saved a key for this model's provider. */
  hasKey: boolean;
  /** Low / Medium / High can be chosen for it; otherwise its effort is fixed. */
  supportsEffort: boolean;
}

/**
 * The model for all of the user's agents and chats, chosen in the chat box.
 * The choice is saved on the user (PATCH /auth/setting), so every chat --
 * any agent, any thread, the builder's chat -- shows and uses the same model.
 * Default (and Default - 1 / Default - 2) run on the platform's key; every
 * other model is BYOK -- including the Gemini models behind the defaults, under
 * their own names -- and can be
 * picked once its provider's key is saved in Provider Keys.
 */
export function ModelPicker() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const { data: catalog = [], isLoading: isCatalogLoading } = useQuery<ModelCatalogProvider[]>({
    queryKey: ["model-catalog"],
    queryFn: () => modelService.getCatalog(),
  });
  const { data: credentials = [] } = useQuery<LlmCredential[]>({
    queryKey: ["llm-credentials"],
    queryFn: () => modelService.getCredentials(),
  });

  const withKey = new Set(credentials.map((credential) => credential.provider_id));
  // The platform's models -- Default, Default - 1, Default - 2 -- on its own key.
  const defaults = catalog.find((provider) => provider.provider_id === DEFAULT_MODEL_ID)?.models ?? [
    { id: DEFAULT_MODEL_ID, model_name: DEFAULT_MODEL_ID, display_name: "Default" },
  ];
  const byok: PickerModel[] = catalog
    .filter((provider) => provider.provider_id !== DEFAULT_MODEL_ID)
    .flatMap((provider) =>
      provider.models.map((model) => ({
        id: model.id,
        name: model.display_name,
        provider: provider.display_name,
        hasKey: withKey.has(provider.provider_id),
        supportsEffort: !!model.supports_effort,
      })),
    )
    // Models the user can use now come first, right after Default.
    .sort((a, b) => Number(b.hasKey) - Number(a.hasKey));
  const value = user?.llm_model_id ?? DEFAULT_MODEL_ID;
  const selectedName =
    defaults.find((model) => model.id === value)?.display_name ?? byok.find((model) => model.id === value)?.name ?? "Default";
  const missingKeys = byok.some((model) => !model.hasKey);
  // The platform's own models (Default...) have a fixed effort, like any
  // model without effort levels.
  const effortChoosable = byok.find((model) => model.id === value)?.supportsEffort ?? false;
  const effort: ReasoningEffort = user?.reasoning_effort ?? "medium";

  // One mutation for both choices: shown at once in every chat (the shared
  // ["me"] user), rolled back if saving fails.
  const { mutate: save, isPending, variables } = useMutation({
    mutationFn: (change: SettingChange) => authService.updateSettings(change.request),
    onMutate: ({ shown }) => {
      const previous = queryClient.getQueryData<User>(["me"]);
      queryClient.setQueryData<User>(["me"], (prev) => (prev ? { ...prev, ...shown } : prev));
      return { previous };
    },
    onSuccess: (updated) => queryClient.setQueryData(["me"], updated),
    onError: (error, change, context) => {
      if (context?.previous) queryClient.setQueryData(["me"], context.previous);
      const what = change.request.llm_model_id ? "model" : "effort";
      toast.error(getApiErrorMessage(error, `Couldn't change the ${what}. Please try again.`));
    },
  });
  // Only a model change locks the picker: an effort change happens in the open menu.
  const isModelPending = isPending && !!variables?.request.llm_model_id;
  const selectModel = (modelId: string) =>
    save({ request: { llm_model_id: modelId }, shown: { llm_model_id: modelId === DEFAULT_MODEL_ID ? null : modelId } });
  const changeEffort = (next: ReasoningEffort) => {
    if (effortChoosable && next !== effort) save({ request: { reasoning_effort: next }, shown: { reasoning_effort: next } });
  };
  // In the open menu, Left / Right move the effort (Up / Down stay on the models).
  const onMenuKeyDown = (event: React.KeyboardEvent) => {
    if (!effortChoosable || (event.key !== "ArrowLeft" && event.key !== "ArrowRight")) return;
    event.preventDefault();
    const at = EFFORTS.findIndex((e) => e.value === effort) + (event.key === "ArrowRight" ? 1 : -1);
    if (at >= 0 && at < EFFORTS.length) changeEffort(EFFORTS[at].value);
  };
  const effortLabel = effortChoosable ? EFFORTS.find((e) => e.value === effort)?.label : "Fixed";

  const effortRow = (
    <div
      className="flex items-center justify-between gap-3 border-t border-border-soft px-3 py-2 text-xs"
      title={effortChoosable ? "Use ← and → to change" : "This model's effort is set by the platform"}
    >
      <span className="text-foreground">
        Effort <span className="text-muted-foreground">({effortLabel})</span>
      </span>
      <span
        role="radiogroup"
        aria-label="Reasoning effort"
        aria-disabled={!effortChoosable || undefined}
        className="flex items-center rounded-full bg-muted px-1"
      >
        {EFFORTS.map((option) => {
          const checked = effortChoosable && option.value === effort;
          return (
            <button
              key={option.value}
              type="button"
              role="radio"
              aria-checked={checked}
              aria-label={option.hint}
              title={effortChoosable ? option.hint : undefined}
              disabled={!effortChoosable}
              // Pointer only: Radix keeps keyboard focus on the model list
              // (Left / Right change the effort instead).
              tabIndex={-1}
              onPointerDown={(event) => event.preventDefault()}
              onClick={() => changeEffort(option.value)}
              className="grid size-5 place-items-center rounded-full disabled:cursor-not-allowed"
            >
              <span
                aria-hidden="true"
                className={cn(
                  "rounded-full transition-all",
                  checked ? "size-3 bg-foreground" : "size-1 bg-muted-foreground/60",
                  !effortChoosable && "opacity-50",
                )}
              />
            </button>
          );
        })}
      </span>
      <span className="sr-only" aria-live="polite">
        {effortChoosable ? `Effort ${effortLabel}` : ""}
      </span>
    </div>
  );

  return (
    <Select
      value={value}
      onValueChange={(next) => next !== value && selectModel(next)}
      disabled={!user || isCatalogLoading || isModelPending}
    >
      <SelectTrigger
        aria-label={effortChoosable ? `Model: ${selectedName}, effort ${effortLabel}` : "Model"}
        className="h-8 w-auto max-w-44 gap-1.5 rounded-full border-border-soft bg-transparent px-3 text-xs text-muted-foreground hover:text-foreground sm:max-w-64 dark:bg-transparent"
      >
        {/* "Model · High" (three dots on a phone); the model's name gives way first. A
            fixed effort isn't shown: there is nothing to choose. */}
        <SelectValue>
          {/* Radix's value element takes no class: the row is this span. */}
          <span className="flex min-w-0 items-center gap-1.5">
            <span className="min-w-0 truncate">{selectedName}</span>
            {effortChoosable && (
              <>
                <span aria-hidden="true" className="hidden shrink-0 text-foreground/80 sm:inline">
                  · {effortLabel}
                </span>
                <EffortMeter effort={effort} className="sm:hidden" />
              </>
            )}
          </span>
        </SelectValue>
      </SelectTrigger>
      <SelectContent align="start" className="max-h-80 w-64" footer={effortRow} onKeyDown={onMenuKeyDown}>
        {defaults.map((model) => (
          <SelectItem key={model.id} value={model.id}>
            {model.display_name}
          </SelectItem>
        ))}
        {byok.map((model) => (
          <SelectItem
            key={model.id}
            value={model.id}
            disabled={!model.hasKey}
            aria-label={model.hasKey ? `${model.name} (BYOK)` : `${model.name} (BYOK, add your ${model.provider} key first)`}
            // The item text fills the row so the BYOK badge sits at the right edge.
            className="mt-0.5 bg-muted/70 backdrop-blur-sm [&>span:last-child]:w-full"
          >
            <span className="flex w-full min-w-0 items-center justify-between gap-2">
              <span className="truncate">{model.name}</span>
              <span className="shrink-0 rounded-full border border-border px-1.5 py-px text-[10px] font-semibold tracking-wide text-muted-foreground">
                BYOK
              </span>
            </span>
          </SelectItem>
        ))}
        {missingKeys && (
          <>
            <SelectSeparator />
            <p className="px-2 py-1.5 text-xs text-muted-foreground">
              To use a BYOK model, add its provider key in{" "}
              <Link href="/settings/provider-secrets" className="underline hover:text-foreground">
                Provider Keys
              </Link>
              .
            </p>
          </>
        )}
      </SelectContent>
    </Select>
  );
}

/** The chosen effort as three dots, filled up to its level (Low one, High all three). */
function EffortMeter({ effort, className }: { effort: ReasoningEffort; className?: string }) {
  const level = EFFORTS.findIndex((e) => e.value === effort) + 1;
  return (
    <span aria-hidden="true" className={cn("flex shrink-0 items-center gap-0.5", className)}>
      {EFFORTS.map((option, i) => (
        <span key={option.value} className={cn("size-1 rounded-full", i < level ? "bg-foreground/80" : "bg-muted-foreground/40")} />
      ))}
    </span>
  );
}
