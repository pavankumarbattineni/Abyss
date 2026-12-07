"use client";

import { Fragment, useMemo } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { parseAsInteger, parseAsString, useQueryState } from "nuqs";
import { ArrowLeft } from "lucide-react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue, Skeleton } from "@/components/ui";
import { formatCost, formatTokens, formatTokensExact, topModels } from "@/lib/trace-format";
import { cn } from "@/lib/utils";
import { usageService } from "@/services";
import type { TokenPrices, TokenTally, TokenUsageDay, TokenUsageModel, TokenUsageProvider, TokenUsageResponse } from "@/types";

/** The four kinds of token, in a fixed color order (validated for color-blind
 * readers, light and dark). Together they make the total; reasoning is part of output. */
const CATEGORIES = [
  { key: "uncached_input_tokens", label: "Uncached input", hint: "Input not served from the cache, at the full price", color: "var(--viz-1)" },
  { key: "cache_read_tokens", label: "Cache read", hint: "Input read from the provider's prompt cache, at a fraction of the price", color: "var(--viz-2)" },
  { key: "cache_write_tokens", label: "Cache write", hint: "Input written to the prompt cache for later calls", color: "var(--viz-3)" },
  { key: "output_tokens", label: "Output", hint: "What the models wrote, reasoning included", color: "var(--viz-4)" },
] as const satisfies readonly { key: keyof TokenTally; label: string; hint: string; color: string }[];

/** Input is the three input kinds together; shown as a subtotal right after the last of them. */
const LAST_INPUT_KEY = "cache_write_tokens";
const INPUT_HINT = "All input tokens: uncached input + cache read + cache write";

function inputOf(row: { uncached_input_tokens: number; cache_read_tokens: number; cache_write_tokens: number }): number {
  return (row.uncached_input_tokens ?? 0) + (row.cache_read_tokens ?? 0) + (row.cache_write_tokens ?? 0);
}

const RANGES = [
  { days: 7, label: "7 days" },
  { days: 30, label: "30 days" },
  { days: 0, label: "All time" },
] as const;
const ALL_MODELS = "all";

export const TokenUsagePage = () => {
  const [days, setDays] = useQueryState("days", parseAsInteger.withDefault(0));
  const [model, setModel] = useQueryState("model", parseAsString.withDefault(ALL_MODELS));
  const { data, isLoading, isError } = useQuery<TokenUsageResponse>({
    queryKey: ["usage", "tokens", days, model],
    queryFn: () => usageService.getTokens({ days: days || undefined, model: model === ALL_MODELS ? undefined : model }),
    placeholderData: (previous) => previous,
  });

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-5">
      <Link
        href="/usage"
        className="inline-flex w-fit items-center gap-1 rounded text-sm text-muted-foreground hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
      >
        <ArrowLeft className="size-4" aria-hidden="true" /> Usage
      </Link>
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-foreground">Token usage</h1>
          <p className="text-sm text-muted-foreground">Every token your agents used, by kind, by model and by provider.</p>
        </div>
        {/* Filters: one row above the charts */}
        <div className="flex flex-wrap items-center gap-2">
          <div role="tablist" aria-label="Period" className="inline-flex rounded-lg border border-border bg-card p-0.5">
            {RANGES.map((range) => (
              <button
                key={range.days}
                type="button"
                role="tab"
                aria-selected={days === range.days}
                onClick={() => void setDays(range.days || null)}
                className={cn(
                  "rounded-md px-3 py-1.5 text-xs font-medium transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none",
                  days === range.days ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground",
                )}
              >
                {range.label}
              </button>
            ))}
          </div>
          <Select value={model} onValueChange={(value) => void setModel(value === ALL_MODELS ? null : value)}>
            <SelectTrigger className="w-56" aria-label="Model">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value={ALL_MODELS}>All models</SelectItem>
              {model !== ALL_MODELS && !data?.by_model.some((m) => m.model === model) && (
                <SelectItem value={model}>{model}</SelectItem>
              )}
              {data?.by_model.map((m) => (
                <SelectItem key={m.model} value={m.model}>
                  {m.model}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </header>

      {isLoading || !data ? (
        isError ? (
          <p className="rounded-xl border border-dashed border-border p-10 text-center text-sm text-muted-foreground">
            Token usage didn&apos;t load. Reload the page to try again.
          </p>
        ) : (
          <div className="flex flex-col gap-4">
            <Skeleton className="h-40 w-full" />
            <Skeleton className="h-72 w-full" />
          </div>
        )
      ) : (
        <>
          <Headline data={data} />
          <DailyChart days={data.days} rows={data.by_day} />
          <ModelBreakdown models={data.by_model} selected={model === ALL_MODELS ? null : model} onSelect={(name) => void setModel(name)} />
          <ProviderBreakdown providers={data.by_provider ?? []} />
        </>
      )}
    </div>
  );
};

/** The total, prominent; then how it splits into the four kinds. */
function Headline({ data }: { data: TokenUsageResponse }) {
  const t = data.totals;
  const scope = `${data.model ?? "All models"} · ${data.days ? `last ${data.days} days` : "all time"}`;
  return (
    <section aria-labelledby="token-total" className="grid gap-6 rounded-xl border border-border bg-card p-5 lg:grid-cols-[minmax(0,20rem)_minmax(0,1fr)]">
      <div>
        <h2 id="token-total" className="text-sm text-muted-foreground">
          Total tokens <span className="text-xs">({scope})</span>
        </h2>
        <p className="mt-1 font-mono text-4xl font-semibold tracking-tight tabular-nums text-foreground sm:text-5xl" title={`${formatTokensExact(t.total_tokens)} tokens`}>
          {formatTokens(t.total_tokens)}
        </p>
        <p className="mt-1 font-mono text-sm tabular-nums text-muted-foreground">{formatTokensExact(t.total_tokens)}</p>
        <dl className="mt-4 grid grid-cols-3 gap-3 text-sm">
          <Fact label="Cost" value={formatCost(t.cost_usd)} />
          <Fact label="Runs" value={data.runs.toLocaleString()} />
          <Fact label="Model calls" value={t.calls ? t.calls.toLocaleString() : "—"} />
        </dl>
      </div>

      <div className="flex min-w-0 flex-col gap-3">
        {/* One bar, the whole total: each kind's share (2px gaps between them) */}
        <div className="flex h-3 w-full gap-0.5 overflow-hidden rounded" role="img" aria-label="Share of each kind of token">
          {CATEGORIES.map((c) =>
            t[c.key] > 0 ? (
              <span key={c.key} className="h-full first:rounded-l last:rounded-r" style={{ flexGrow: t[c.key], background: c.color }} />
            ) : null,
          )}
        </div>
        {/* The same numbers, exactly: the table view */}
        <table className="w-full text-sm">
          <thead className="sr-only">
            <tr>
              <th scope="col">Kind</th>
              <th scope="col">Tokens</th>
              <th scope="col">Share</th>
            </tr>
          </thead>
          <tbody>
            {CATEGORIES.map((c) => (
              <Fragment key={c.key}>
                <tr className="border-b border-border-soft last:border-b-0">
                  <th scope="row" className="py-1.5 text-left font-normal">
                    <span className="flex items-center gap-2" title={c.hint}>
                      <span className="size-2.5 shrink-0 rounded-[3px]" style={{ background: c.color }} aria-hidden="true" />
                      <span className="text-foreground">{c.label}</span>
                    </span>
                  </th>
                  <td className="py-1.5 text-right font-mono tabular-nums text-foreground">{formatTokensExact(t[c.key])}</td>
                  <td className="w-16 py-1.5 text-right font-mono text-xs tabular-nums text-muted-foreground">{share(t[c.key], t.total_tokens)}</td>
                </tr>
                {c.key === LAST_INPUT_KEY && (
                  <tr className="border-b border-border-soft bg-muted/40">
                    <th scope="row" className="py-1.5 pl-[1.125rem] text-left font-medium text-foreground" title={INPUT_HINT}>
                      Input <span className="text-xs font-normal text-muted-foreground">(uncached + cache read + cache write)</span>
                    </th>
                    <td className="py-1.5 text-right font-mono font-semibold tabular-nums text-foreground">{formatTokensExact(inputOf(t))}</td>
                    <td className="w-16 py-1.5 text-right font-mono text-xs tabular-nums text-muted-foreground">{share(inputOf(t), t.total_tokens)}</td>
                  </tr>
                )}
              </Fragment>
            ))}
            <tr>
              <th scope="row" className="py-1.5 pl-[1.125rem] text-left text-xs font-normal text-muted-foreground">of the output, reasoning</th>
              <td className="py-1.5 text-right font-mono text-xs tabular-nums text-muted-foreground">{formatTokensExact(t.reasoning_tokens)}</td>
              <td />
            </tr>
          </tbody>
        </table>
        <p className="text-xs text-muted-foreground">
          Input {formatTokensExact(t.input_tokens)} (uncached, cache read and cache write) + output {formatTokensExact(t.output_tokens)} = {formatTokensExact(t.total_tokens)}.
        </p>
      </div>
    </section>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="font-mono tabular-nums text-foreground">{value}</dd>
    </div>
  );
}

function share(part: number, total: number): string {
  if (!total || !part) return "0%";
  const rate = part / total;
  return rate < 0.001 ? "<0.1%" : `${(rate * 100).toFixed(1)}%`;
}

function Legend() {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
      {CATEGORIES.map((c) => (
        <span key={c.key} className="flex items-center gap-1.5">
          <span className="size-2.5 rounded-[3px]" style={{ background: c.color }} aria-hidden="true" /> {c.label}
        </span>
      ))}
    </div>
  );
}

interface DayRow extends Pick<TokenUsageDay, "uncached_input_tokens" | "cache_read_tokens" | "cache_write_tokens" | "output_tokens" | "total_tokens"> {
  date: string;
  label: string;
}

/** Every day of the range (all time: from the first day with usage), quiet days included. */
function fillDays(days: number | null, rows: TokenUsageDay[]): DayRow[] {
  const byDate = new Map(rows.map((r) => [r.date, r]));
  const today = new Date();
  const end = Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate());
  const first = days ? end - (days - 1) * 86_400_000 : rows.length ? Date.parse(`${rows[0].date}T00:00:00Z`) : end;
  const out: DayRow[] = [];
  for (let at = first; at <= end; at += 86_400_000) {
    const date = new Date(at).toISOString().slice(0, 10);
    const row = byDate.get(date);
    out.push({
      date,
      label: new Date(at).toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" }),
      uncached_input_tokens: row?.uncached_input_tokens ?? 0,
      cache_read_tokens: row?.cache_read_tokens ?? 0,
      cache_write_tokens: row?.cache_write_tokens ?? 0,
      output_tokens: row?.output_tokens ?? 0,
      total_tokens: row?.total_tokens ?? 0,
    });
  }
  return out;
}

function StackTooltip({ active, payload, title }: { active?: boolean; payload?: { payload: Record<string, unknown> }[]; title: (row: Record<string, unknown>) => string }) {
  if (!active || !payload?.length) return null;
  const row = payload[0].payload as Record<string, number> & Record<string, unknown>;
  return (
    <div className="rounded-lg border border-border bg-popover px-3 py-2 text-xs shadow-md">
      <p className="mb-1 font-medium text-foreground">{title(row)}</p>
      {[...CATEGORIES].reverse().map((c) => (
        <p key={c.key} className="flex items-center justify-between gap-4 text-muted-foreground">
          <span className="flex items-center gap-1.5">
            <span className="size-2 rounded-[2px]" style={{ background: c.color }} aria-hidden="true" />
            {c.label}
          </span>
          <span className="font-mono tabular-nums text-foreground">{formatTokensExact(row[c.key] as number)}</span>
        </p>
      ))}
      <p className="mt-1 flex justify-between gap-4 border-t border-border pt-1 text-muted-foreground">
        Input <span className="font-mono tabular-nums text-foreground">{formatTokensExact(inputOf(row as unknown as Parameters<typeof inputOf>[0]))}</span>
      </p>
      <p className="flex justify-between gap-4 text-muted-foreground">
        Total <span className="font-mono tabular-nums text-foreground">{formatTokensExact(row.total_tokens as number)}</span>
      </p>
    </div>
  );
}

const AXIS_TICK = { fontSize: 11, fill: "var(--muted-foreground)" };

function DailyChart({ days, rows }: { days: number | null; rows: TokenUsageDay[] }) {
  const data = useMemo(() => fillDays(days, rows), [days, rows]);
  return (
    <section aria-labelledby="tokens-per-day" className="rounded-xl border border-border bg-card p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 id="tokens-per-day" className="text-sm font-semibold text-foreground">
          Tokens per day
        </h2>
        <Legend />
      </div>
      <div className="h-64" role="img" aria-label="Tokens per day, by kind">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ top: 4, right: 4, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--border)" />
            <XAxis dataKey="label" tickLine={false} axisLine={false} tick={AXIS_TICK} interval="preserveStartEnd" minTickGap={16} />
            <YAxis tickLine={false} axisLine={false} width={48} tick={AXIS_TICK} tickFormatter={(v: number) => formatTokens(v)} />
            <Tooltip
              content={<StackTooltip title={(row) => String(row.label)} />}
              cursor={{ fill: "var(--muted)", opacity: 0.6 }}
            />
            {CATEGORIES.map((c, i) => (
              <Bar
                key={c.key}
                dataKey={c.key}
                stackId="tokens"
                fill={c.color}
                stroke="var(--card)"
                strokeWidth={1}
                maxBarSize={32}
                radius={i === CATEGORIES.length - 1 ? [4, 4, 0, 0] : 0}
                isAnimationActive={false}
              />
            ))}
          </BarChart>
        </ResponsiveContainer>
      </div>
    </section>
  );
}

const TOP_MODELS = 5;

/** The top five models' tokens by kind, the rest as "Others": a bar each (click a
 * model to filter), then the exact numbers. The rows add up to the total. */
function ModelBreakdown({ models: all, selected, onSelect }: { models: TokenUsageModel[]; selected: string | null; onSelect: (model: string) => void }) {
  const models = useMemo(
    () => topModels(all, TOP_MODELS).map((row) => ({ ...row, label: row.others ? `Others (${row.others.length})` : row.model })),
    [all],
  );
  const grouped = models.find((row) => row.others);
  const height = Math.max(120, models.length * 40 + 24);
  return (
    <section aria-labelledby="tokens-by-model" className="rounded-xl border border-border bg-card p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 id="tokens-by-model" className="text-sm font-semibold text-foreground">
            By model
          </h2>
          {grouped?.others && (
            <p className="text-xs text-muted-foreground">
              Top {TOP_MODELS} of {all.length} models; the other {grouped.others.length} are added up as Others.
            </p>
          )}
        </div>
        <Legend />
      </div>
      {models.length === 0 ? (
        <p className="py-8 text-center text-sm text-muted-foreground">No model calls in this period.</p>
      ) : (
        <>
          <div style={{ height }} role="img" aria-label="Tokens per model, by kind">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={models} layout="vertical" margin={{ top: 0, right: 8, bottom: 0, left: 0 }}>
                <CartesianGrid horizontal={false} stroke="var(--border)" />
                <XAxis type="number" tickLine={false} axisLine={false} tick={AXIS_TICK} tickFormatter={(v: number) => formatTokens(v)} />
                <YAxis type="category" dataKey="label" tickLine={false} axisLine={false} width={150} tick={AXIS_TICK} />
                <Tooltip content={<StackTooltip title={(row) => String(row.label)} />} cursor={{ fill: "var(--muted)", opacity: 0.6 }} />
                {CATEGORIES.map((c, i) => (
                  <Bar
                    key={c.key}
                    dataKey={c.key}
                    stackId="tokens"
                    fill={c.color}
                    stroke="var(--card)"
                    strokeWidth={1}
                    barSize={18}
                    radius={i === CATEGORIES.length - 1 ? [0, 4, 4, 0] : 0}
                    isAnimationActive={false}
                    cursor="pointer"
                    onClick={(item) => {
                      const row = item.payload as { model?: string; others?: string[] } | undefined;
                      if (row?.model && !row.others) onSelect(row.model);
                    }}
                  />
                ))}
              </BarChart>
            </ResponsiveContainer>
          </div>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[50rem] text-sm">
              <thead className="border-b border-border text-xs text-muted-foreground">
                <tr>
                  <th scope="col" className="py-2 pr-3 text-left font-medium">Model</th>
                  {CATEGORIES.map((c) => (
                    <Fragment key={c.key}>
                      <th scope="col" className="px-3 py-2 text-right font-medium">{c.label}</th>
                      {c.key === LAST_INPUT_KEY && <th scope="col" className="px-3 py-2 text-right font-medium text-foreground" title={INPUT_HINT}>Input</th>}
                    </Fragment>
                  ))}
                  <th scope="col" className="px-3 py-2 text-right font-medium">Total</th>
                  <th scope="col" className="py-2 pl-3 text-right font-medium">Cost</th>
                </tr>
              </thead>
              <tbody>
                {models.map((m) => (
                  <tr key={m.others ? "__others" : m.model} className={cn("border-b border-border-soft last:border-b-0", !m.others && selected === m.model && "bg-accent")}>
                    <th scope="row" className="py-2 pr-3 text-left font-normal">
                      {m.others ? (
                        <span className="text-xs text-foreground" title={m.others.join(", ")}>
                          {m.label} <span className="text-muted-foreground">models</span>
                        </span>
                      ) : (
                        <button
                          type="button"
                          onClick={() => onSelect(m.model)}
                          className="rounded font-mono text-xs text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
                        >
                          {m.model}
                        </button>
                      )}
                    </th>
                    {CATEGORIES.map((c) => (
                      <Fragment key={c.key}>
                        <td className="px-3 py-2 text-right font-mono tabular-nums text-foreground">{formatTokensExact(m[c.key])}</td>
                        {c.key === LAST_INPUT_KEY && (
                          <td className="bg-muted/40 px-3 py-2 text-right font-mono font-medium tabular-nums text-foreground">{formatTokensExact(inputOf(m))}</td>
                        )}
                      </Fragment>
                    ))}
                    <td className="px-3 py-2 text-right font-mono font-medium tabular-nums text-foreground">{formatTokensExact(m.total_tokens)}</td>
                    <td className="py-2 pl-3 text-right font-mono tabular-nums text-muted-foreground">{formatCost(m.cost_usd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}

const PROVIDER_NAMES: Record<string, string> = { openai: "OpenAI", anthropic: "Anthropic", google: "Google" };

function providerName(provider: string): string {
  return PROVIDER_NAMES[provider] ?? (provider === "unknown" ? "Unknown provider" : provider);
}

function keyName(source: string): string {
  return source === "byok" ? "Your key" : "Abyss key";
}

function formatPrice(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return `$${value.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 4 })}`;
}

/** The cost unrounded, to compare with a provider dashboard to the cent. */
function exactCost(value: number): string {
  return `$${value.toFixed(6)} exactly`;
}

/** Tokens and cost per provider, split by whose key paid: a bar each, then
 * every provider's exact numbers per model with the prices used. The rows on
 * your own key are what that provider bills you, so they can be checked
 * against its usage dashboard. Together the rows add up to the total. */
function ProviderBreakdown({ providers }: { providers: TokenUsageProvider[] }) {
  const rows = useMemo(
    () => providers.map((p) => ({ ...p, label: `${providerName(p.provider)} · ${keyName(p.source)}` })),
    [providers],
  );
  const height = Math.max(96, rows.length * 40 + 24);
  return (
    <section aria-labelledby="tokens-by-provider" className="rounded-xl border border-border bg-card p-4">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 id="tokens-by-provider" className="text-sm font-semibold text-foreground">
            By provider
          </h2>
          <p className="max-w-prose text-xs text-muted-foreground">
            Your key: calls billed to your own API key, to compare with that provider&apos;s usage dashboard for the same UTC dates. Abyss key: calls Abyss paid for, which won&apos;t show there.
          </p>
        </div>
        <Legend />
      </div>
      {rows.length === 0 ? (
        <p className="py-8 text-center text-sm text-muted-foreground">No model calls in this period.</p>
      ) : (
        <>
          <div style={{ height }} role="img" aria-label="Tokens per provider and key, by kind">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={rows} layout="vertical" margin={{ top: 0, right: 8, bottom: 0, left: 0 }}>
                <CartesianGrid horizontal={false} stroke="var(--border)" />
                <XAxis type="number" tickLine={false} axisLine={false} tick={AXIS_TICK} tickFormatter={(v: number) => formatTokens(v)} />
                <YAxis type="category" dataKey="label" tickLine={false} axisLine={false} width={150} tick={AXIS_TICK} />
                <Tooltip content={<StackTooltip title={(row) => `${String(row.label)} · ${formatCost(row.cost_usd as number)}`} />} cursor={{ fill: "var(--muted)", opacity: 0.6 }} />
                {CATEGORIES.map((c, i) => (
                  <Bar
                    key={c.key}
                    dataKey={c.key}
                    stackId="tokens"
                    fill={c.color}
                    stroke="var(--card)"
                    strokeWidth={1}
                    barSize={18}
                    radius={i === CATEGORIES.length - 1 ? [0, 4, 4, 0] : 0}
                    isAnimationActive={false}
                  />
                ))}
              </BarChart>
            </ResponsiveContainer>
          </div>
          <div className="mt-4 flex flex-col gap-4">
            {rows.map((p) => (
              <ProviderTable key={`${p.provider}:${p.source}`} provider={p} />
            ))}
          </div>
          <p className="mt-3 text-xs text-muted-foreground">
            Prices are USD per 1M tokens from Abyss&apos;s price table; a cache write is billed at 1.25× input, and reasoning at the output price. Uncached input + cache read + cache write = all input. The provider&apos;s invoice is final (batch or long-context rates, credits and taxes aren&apos;t included here).
          </p>
        </>
      )}
    </section>
  );
}

/** A provider's numbers per model, each with the unit prices its cost used, then the provider's total. */
function ProviderTable({ provider: p }: { provider: TokenUsageProvider & { label: string } }) {
  const cell = "px-3 py-2 text-right font-mono tabular-nums";
  return (
    <div className="overflow-x-auto rounded-lg border border-border-soft">
      <table className="w-full min-w-[58rem] text-sm">
        <caption className="border-b border-border-soft px-3 py-2 text-left">
          <span className="font-medium text-foreground">{providerName(p.provider)}</span>{" "}
          <span
            className={cn(
              "ml-1 rounded-full border px-2 py-0.5 text-[11px]",
              p.source === "byok" ? "border-primary/40 text-foreground" : "border-border text-muted-foreground",
            )}
          >
            {keyName(p.source)}
          </span>
          <span className="ml-2 font-mono text-xs tabular-nums text-muted-foreground">
            {formatTokensExact(p.total_tokens)} tokens · {formatCost(p.cost_usd)}
          </span>
        </caption>
        <thead className="border-b border-border-soft text-xs text-muted-foreground">
          <tr>
            <th scope="col" className="px-3 py-2 text-left font-medium">Model</th>
            {CATEGORIES.map((c) => (
              <Fragment key={c.key}>
                <th scope="col" className="px-3 py-2 text-right font-medium">{c.label}</th>
                {c.key === LAST_INPUT_KEY && <th scope="col" className="px-3 py-2 text-right font-medium text-foreground" title={INPUT_HINT}>Input</th>}
              </Fragment>
            ))}
            <th scope="col" className="px-3 py-2 text-right font-medium" title="Part of the output">Reasoning</th>
            <th scope="col" className="px-3 py-2 text-right font-medium">Total</th>
            <th scope="col" className="px-3 py-2 text-right font-medium">Calls</th>
            <th scope="col" className="px-3 py-2 text-right font-medium">Cost</th>
          </tr>
        </thead>
        <tbody>
          {p.models.map((m) => (
            <tr key={m.model} className="border-b border-border-soft align-top">
              <th scope="row" className="px-3 py-2 text-left font-normal">
                <span className="font-mono text-xs text-foreground">{m.model}</span>
              </th>
              {CATEGORIES.map((c) => {
                const price = m.prices?.[PRICE_OF[c.key]];
                return (
                  <Fragment key={c.key}>
                    <td className={cell}>
                      <span className="block text-foreground">{formatTokensExact(m[c.key])}</span>
                      <span className="block text-[11px] text-muted-foreground" title="USD per 1M tokens">
                        {m.prices ? `${formatPrice(price)} / 1M` : "no price"}
                      </span>
                    </td>
                    {c.key === LAST_INPUT_KEY && <td className={cn(cell, "bg-muted/40 font-medium text-foreground")}>{formatTokensExact(inputOf(m))}</td>}
                  </Fragment>
                );
              })}
              <td className={cn(cell, "text-muted-foreground")}>{formatTokensExact(m.reasoning_tokens)}</td>
              <td className={cn(cell, "font-medium text-foreground")}>{formatTokensExact(m.total_tokens)}</td>
              <td className={cn(cell, "text-muted-foreground")}>{m.calls ? m.calls.toLocaleString() : "—"}</td>
              <td className={cn(cell, "text-foreground")} title={exactCost(m.cost_usd)}>{formatCost(m.cost_usd)}</td>
            </tr>
          ))}
          <tr className="bg-muted/40">
            <th scope="row" className="px-3 py-2 text-left text-xs font-medium text-foreground">Total</th>
            {CATEGORIES.map((c) => (
              <Fragment key={c.key}>
                <td className={cn(cell, "text-foreground")}>{formatTokensExact(p[c.key])}</td>
                {c.key === LAST_INPUT_KEY && <td className={cn(cell, "font-semibold text-foreground")}>{formatTokensExact(inputOf(p))}</td>}
              </Fragment>
            ))}
            <td className={cn(cell, "text-muted-foreground")}>{formatTokensExact(p.reasoning_tokens)}</td>
            <td className={cn(cell, "font-semibold text-foreground")}>{formatTokensExact(p.total_tokens)}</td>
            <td className={cn(cell, "text-muted-foreground")}>{p.calls ? p.calls.toLocaleString() : "—"}</td>
            <td className={cn(cell, "font-semibold text-foreground")} title={exactCost(p.cost_usd)}>{formatCost(p.cost_usd)}</td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}

/** Which unit price each kind of token is billed at. */
const PRICE_OF: Record<(typeof CATEGORIES)[number]["key"], keyof TokenPrices> = {
  uncached_input_tokens: "input",
  cache_read_tokens: "cache_read",
  cache_write_tokens: "cache_write",
  output_tokens: "output",
};
