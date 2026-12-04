import { type FormEvent, useState } from "react";

import { type Budget, useAiSettings, useChangeLimits } from "@/api/ai";
import { Meter } from "@/components/ai/Meter";
import { FormError } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatInstant } from "@/lib/dates";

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

/** The owner's daily limits, for every member: empty goes back to the server's default. */
export function LimitsEditor() {
  const settings = useAiSettings(true);
  const change = useChangeLimits();
  const limits = settings.data?.limits;
  const [daily, setDaily] = useState<string | null>(null);
  const [mail, setMail] = useState<string | null>(null);
  if (!limits) return null;

  function submit(event: FormEvent) {
    event.preventDefault();
    change.mutate({
      daily_calls: asNumber(daily ?? String(limits?.daily_calls ?? "")),
      mail_reads: asNumber(mail ?? String(limits?.mail_reads ?? "")),
    });
  }

  return (
    <form onSubmit={submit} className="grid gap-4 text-sm sm:grid-cols-[1fr_1fr_auto] sm:items-end">
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="limit-daily">Model calls a person a day</Label>
        <Input
          id="limit-daily"
          inputMode="numeric"
          placeholder={String(limits.default_daily_calls)}
          value={daily ?? String(limits.daily_calls)}
          onChange={(event) => setDaily(event.target.value)}
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor="limit-mail">Emails read a person a day</Label>
        <Input
          id="limit-mail"
          inputMode="numeric"
          placeholder={String(limits.default_mail_reads)}
          value={mail ?? String(limits.mail_reads)}
          onChange={(event) => setMail(event.target.value)}
        />
      </div>
      <Button type="submit" variant="outline" disabled={change.isPending}>
        Save the limits
      </Button>
      <p className="text-xs leading-relaxed text-muted-foreground sm:col-span-3">
        Empty goes back to the server's default ({limits.default_daily_calls} and {limits.default_mail_reads}). The
        gateway's budget still bounds everything.
      </p>
      {change.isError && <FormError className="sm:col-span-3">{change.error.message}</FormError>}
    </form>
  );
}
