import { type FormEvent, useState } from "react";

import { type Budget, type LimitsChange, type TaskSetting, useAiSettings, useChangeLimits } from "@/api/ai";
import { Meter } from "@/components/ai/Meter";
import { FormError } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { keptForAsked, keptText, ORIGIN_LABELS } from "@/lib/ai";
import { formatInstant } from "@/lib/dates";

const ORIGINS = ["automatic", "asked"] as const;

/** A time can end in "p.m.", which already closes the sentence that ends with it. */
function beforeFullStop(text: string): string {
  return text.replace(/\.$/, "");
}

const BUDGET_ERRORS: Record<string, string> = {
  no_gateway: "this server has no model gateway set up",
  unreachable: "the gateway did not answer",
  http_401: "the gateway refused the worker's key",
  http_403: "the gateway refused the worker's key",
  http_404: "the gateway does not know that address",
};

/** The gateway key's spend against its budget: when it is spent, every model call fails. */
export function BudgetLine({ budget }: { budget: Budget | null }) {
  if (budget === null) {
    return <p className="text-sm text-muted-foreground">The gateway's budget has not been read yet.</p>;
  }
  if (budget.error && budget.spend_usd === null) {
    return (
      <p className="text-sm text-muted-foreground">
        The gateway's budget could not be read: {BUDGET_ERRORS[budget.error] ?? budget.error}.
      </p>
    );
  }
  const spent = Number(budget.spend_usd ?? 0);
  const of = Number(budget.max_budget_usd ?? 0);
  return (
    <div className="flex flex-col gap-2">
      {of > 0 ? (
        <Meter label="The gateway's budget, every member together" used={Number(spent.toFixed(2))} of={of} unit="US$ " />
      ) : (
        <p className="text-sm">The gateway has spent US$ {spent.toFixed(2)}, with no budget set on the key.</p>
      )}
      <p className="text-xs text-muted-foreground">
        {budget.resets_at && `Resets ${beforeFullStop(formatInstant(budget.resets_at))}. `}
        Read{" "}
        {budget.error
          ? `${formatInstant(budget.checked_at)} (the last reading failed: ${BUDGET_ERRORS[budget.error] ?? budget.error})`
          : beforeFullStop(formatInstant(budget.checked_at))}
        .
      </p>
    </div>
  );
}

function asNumber(text: string): number | null {
  return text.trim() === "" ? null : Number(text);
}

type PerDaySetting = TaskSetting["per_day"][number];

/** The owner's daily limits, for every member: the account's, and each task's own for what runs
 * on a schedule and for what a person asks for. Empty goes back to the server's default. */
export function LimitsEditor() {
  const settings = useAiSettings(true);
  const change = useChangeLimits();
  const [daily, setDaily] = useState<string | null>(null);
  // Only what was edited is sent: a limit left alone keeps its value.
  const [edits, setEdits] = useState<Record<string, string>>({});
  if (!settings.data) return null;
  const { limits } = settings.data;
  const tasks = settings.data.tasks.filter((task) => task.per_day.length > 0);

  const key = (task: string, origin: string) => `${task}:${origin}`;
  const shown = (task: string, entry: PerDaySetting) =>
    edits[key(task, entry.origin)] ?? (entry.limit === null ? "" : String(entry.limit));
  const dailyShown = daily ?? String(limits.daily_calls);
  const dailyNow = asNumber(dailyShown) ?? limits.default_daily_calls;
  const kept = keptForAsked(
    dailyNow,
    tasks.map((task) => ({
      label: task.label,
      per_day: task.per_day.map((entry) => ({
        origin: entry.origin,
        limit: asNumber(shown(task.name, entry)) ?? entry.default,
      })),
    })),
  );

  function submit(event: FormEvent) {
    event.preventDefault();
    const changed: LimitsChange["tasks"] = [];
    for (const task of tasks) {
      const fields: Record<string, number | null> = {};
      for (const entry of task.per_day) {
        const edited = edits[key(task.name, entry.origin)];
        if (edited !== undefined) fields[`${entry.origin}_per_day`] = asNumber(edited);
      }
      if (Object.keys(fields).length) changed.push({ task: task.name, ...fields });
    }
    change.mutate(
      { daily_calls: asNumber(dailyShown), tasks: changed },
      {
        onSuccess: () => {
          setDaily(null);
          setEdits({});
        },
      },
    );
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4 text-sm">
      <div className="flex max-w-xs flex-col gap-1.5">
        <Label htmlFor="limit-daily">Model calls a person a day, every task together</Label>
        <Input
          id="limit-daily"
          inputMode="numeric"
          placeholder={String(limits.default_daily_calls)}
          value={dailyShown}
          onChange={(event) => setDaily(event.target.value)}
        />
      </div>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Each task's own limit</TableHead>
            {ORIGINS.map((origin) => (
              <TableHead key={origin} className="w-24 whitespace-normal sm:w-40">
                {ORIGIN_LABELS[origin]}
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {tasks.map((task) => (
            <TableRow key={task.name}>
              <TableCell className="whitespace-normal">{task.label}</TableCell>
              {ORIGINS.map((origin) => {
                const entry = task.per_day.find((candidate) => candidate.origin === origin);
                return (
                  <TableCell key={origin}>
                    {entry ? (
                      <Input
                        aria-label={`${task.label}, ${ORIGIN_LABELS[origin].toLowerCase()}`}
                        inputMode="numeric"
                        placeholder={entry.default === null ? "—" : String(entry.default)}
                        value={shown(task.name, entry)}
                        onChange={(event) =>
                          setEdits((current) => ({ ...current, [key(task.name, origin)]: event.target.value }))
                        }
                      />
                    ) : (
                      <span className="text-muted-foreground" title="This task never makes calls of this kind">
                        —
                      </span>
                    )}
                  </TableCell>
                );
              })}
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <p className="leading-relaxed" aria-live="polite">
        {keptText(dailyNow, kept)}
      </p>
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" variant="outline" disabled={change.isPending}>
          Save the limits
        </Button>
        <p className="text-xs leading-relaxed text-muted-foreground">
          Empty goes back to the server's default; a task's limit shown as "—" has none of its own. A task's own
          limits sit inside the limit for every task together, and the gateway's budget still bounds everything.
        </p>
      </div>
      {change.isError && <FormError>{change.error.message}</FormError>}
    </form>
  );
}
