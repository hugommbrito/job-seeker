import { useState } from "react";
import { Link, useParams } from "react-router";

import {
  type AiCall,
  type AiCallDetail,
  type Change,
  type Totals,
  useAiCall,
  useAiCalls,
  useAiHistory,
  useAiOverview,
  useAiSettings,
  useTryCall,
} from "@/api/ai";
import { DailyCharts } from "@/components/ai/DailyCharts";
import { RejudgeCard } from "@/components/ai/RejudgeCard";
import { TaskSettings } from "@/components/ai/TaskSettings";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { OUTCOME_LABELS, percent, seconds, tokens, usd } from "@/lib/ai";
import { formatInstant } from "@/lib/dates";

function Figures({ title, totals }: { title: string; totals: Totals }) {
  const rows: [string, string][] = [
    ["Calls", String(totals.calls)],
    ["Answered", String(totals.answered)],
    ["Failed", String(totals.failed)],
    ["Not sent", String(totals.not_sent)],
    ["Tokens in / out", `${tokens(totals.input_tokens + totals.cache_read_tokens + totals.cache_write_tokens)} / ${tokens(totals.output_tokens)}`],
    ["From the cache", percent(totals.cache_hit_rate)],
    ["Cost", usd(totals.cost_usd)],
    ["Cost per answer", usd(totals.cost_per_answer)],
    ["Average wait", seconds(totals.average_latency_ms)],
  ];
  return (
    <div className="flex flex-col gap-1">
      <h3 className="text-sm font-medium">{title}</h3>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-0.5 text-xs">
        {rows.map(([label, value]) => (
          <div key={label} className="flex justify-between gap-2 border-b py-0.5">
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

function OutcomeBadge({ outcome }: { outcome: string }) {
  const variant = outcome === "ok" ? "secondary" : outcome === "duplicate" ? "outline" : "destructive";
  return <Badge variant={variant}>{OUTCOME_LABELS[outcome] ?? outcome}</Badge>;
}

const SENT_STATUS: Record<string, string> = {
  identical: "Exactly what was sent: built again from its source and checked against the call.",
  changed: "Not exactly what was sent.",
  gone: "Cannot be shown again.",
  not_rebuildable: "Cannot be shown again.",
};

/** What the call sent, built again from its source. Untrusted text: shown as text. */
function Sent({ prompt }: { prompt: AiCallDetail["prompt"] }) {
  const shown = prompt.system || prompt.content;
  return (
    <section className="flex flex-col gap-1">
      <h3 className="font-medium">What was sent</h3>
      <p className="text-xs">
        <span className={prompt.status === "identical" ? "" : "text-destructive"}>{SENT_STATUS[prompt.status]}</span>{" "}
        {prompt.note && <span className="text-muted-foreground">{prompt.note}</span>}
      </p>
      {shown && (
        <>
          <details className="text-xs">
            <summary className="cursor-pointer">Instructions{prompt.output && ` (answer asked for: ${prompt.output})`}</summary>
            <pre className="mt-1 max-h-80 overflow-auto rounded-md bg-muted p-2 whitespace-pre-wrap">{prompt.system}</pre>
          </details>
          <details className="text-xs" open>
            <summary className="cursor-pointer">Content</summary>
            <pre className="mt-1 max-h-80 overflow-auto rounded-md bg-muted p-2 whitespace-pre-wrap">{prompt.content}</pre>
          </details>
        </>
      )}
    </section>
  );
}

function Answer({ response }: { response: unknown }) {
  // A model's answer, as the app checked and stored it: text, never markup.
  return (
    <pre className="max-h-80 overflow-auto rounded-md bg-muted p-2 text-xs whitespace-pre-wrap">
      {JSON.stringify(response, null, 2)}
    </pre>
  );
}

/** The owner sends this call's input to another model, a real call, after saying so. */
function TryElsewhere({
  call,
  aliases,
  onSent,
}: {
  call: AiCallDetail;
  aliases: { alias: string; model: string }[];
  onSent: (alias: string) => void;
}) {
  const tryCall = useTryCall();
  const [alias, setAlias] = useState(aliases.find((entry) => entry.alias !== call.alias)?.alias ?? "");
  const [confirming, setConfirming] = useState(false);
  const model = aliases.find((entry) => entry.alias === alias)?.model ?? alias;
  const cost = call.trial_costs[alias];
  return (
    <section className="flex flex-col gap-2 border-t pt-3">
      <h3 className="font-medium">Try it on another model</h3>
      <div className="flex flex-wrap items-end gap-2">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="try-alias">Model</Label>
          <NativeSelect
            id="try-alias"
            value={alias}
            onChange={(event) => {
              setAlias(event.target.value);
              setConfirming(false);
            }}
          >
            {aliases.map((entry) => (
              <NativeSelectOption key={entry.alias} value={entry.alias}>
                {entry.model} ({entry.alias})
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
        {!confirming && (
          <Button variant="outline" size="sm" disabled={!alias} onClick={() => setConfirming(true)}>
            Send to {model}…
          </Button>
        )}
      </div>
      {confirming && (
        <div className="flex flex-col gap-2 rounded-md border p-2 text-xs">
          <p>
            This is a real call, paid for and counted in your daily limit: about {usd(cost)} with {model}. What the app
            uses does not change.
          </p>
          <div className="flex gap-2">
            <Button
              size="sm"
              disabled={tryCall.isPending}
              onClick={() =>
                tryCall.mutate(
                  { id: call.id, alias },
                  {
                    onSuccess: () => {
                      setConfirming(false);
                      onSent(alias);
                    },
                  },
                )
              }
            >
              Send it
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setConfirming(false)}>
              Cancel
            </Button>
          </div>
        </div>
      )}
      {tryCall.isError && (
        <p role="alert" className="text-xs text-destructive">
          {tryCall.error.message}
        </p>
      )}
    </section>
  );
}

/** One call: what it was about, how it ended, what it cost, what was sent and what came back. */
function CallDialog({ id, onClose, canConfigure }: { id: number | null; onClose: () => void; canConfigure: boolean }) {
  const [waitingFor, setWaitingFor] = useState<string | null>(null);
  const detail = useAiCall(id, waitingFor !== null);
  const call = detail.data;
  const settings = useAiSettings(canConfigure && id !== null);
  const arrived = call?.alternatives.some((other) => other.alias === waitingFor);
  if (waitingFor !== null && arrived) setWaitingFor(null);
  const triable = call && (call.prompt.status === "identical" || call.prompt.status === "changed");
  return (
    <Dialog open={id !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Call {id}</DialogTitle>
          <DialogDescription>{call ? formatInstant(call.created_at) : "Loading…"}</DialogDescription>
        </DialogHeader>
        {detail.isError && (
          <p role="alert" className="text-sm text-destructive">
            {detail.error.message}
          </p>
        )}
        {call && (
          <div className="flex flex-col gap-3 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <OutcomeBadge outcome={call.outcome} />
              {call.error && <span className="text-xs text-muted-foreground">Reason: {call.error}</span>}
            </div>
            <dl className="grid grid-cols-2 gap-x-4 gap-y-0.5 text-xs">
              {(
                [
                  ["Model", call.model || "—"],
                  ["Prompt version", call.prompt_version],
                  ["About", `${call.entity_type.replaceAll("_", " ")} ${call.entity_id}`],
                  ["Prompt tokens", tokens(call.input_tokens)],
                  ["Read from the cache", tokens(call.cache_read_tokens)],
                  ["Written to the cache", tokens(call.cache_write_tokens)],
                  ["Answer tokens", tokens(call.output_tokens)],
                  ["Cost", usd(call.cost_usd)],
                  ["Wait", seconds(call.latency_ms)],
                ] as [string, string][]
              ).map(([label, value]) => (
                <div key={label} className="flex justify-between gap-2 border-b py-0.5">
                  <dt className="text-muted-foreground">{label}</dt>
                  <dd className="tabular-nums">{value}</dd>
                </div>
              ))}
            </dl>
            <Sent prompt={call.prompt} />
            <section className="flex flex-col gap-1">
              <h3 className="font-medium">What came back</h3>
              {call.alternatives.length === 0 ? (
                call.response ? (
                  <Answer response={call.response} />
                ) : (
                  <p className="text-xs text-muted-foreground">Nothing usable came back: see how it ended above.</p>
                )
              ) : (
                <div className="grid gap-2 sm:grid-cols-2">
                  <div className="flex min-w-0 flex-col gap-1">
                    <span className="text-xs font-medium">This call · {call.model || call.alias}</span>
                    {call.response ? <Answer response={call.response} /> : <p className="text-xs">Nothing usable.</p>}
                  </div>
                  {call.alternatives.map((other) => (
                    <div key={other.id} className="flex min-w-0 flex-col gap-1">
                      <span className="text-xs font-medium">
                        {other.model || other.alias} · {usd(other.cost_usd)}
                        {!other.same_input && " · asked a newer version of the input"}
                      </span>
                      <Answer response={other.response} />
                    </div>
                  ))}
                </div>
              )}
            </section>
            {waitingFor !== null && (
              <p className="text-xs text-muted-foreground">
                Waiting for {waitingFor} to answer… A call that fails is listed with the others.
              </p>
            )}
            {canConfigure && triable && settings.data && (
              <TryElsewhere
                call={call}
                aliases={settings.data.aliases}
                onSent={(alias) => {
                  setWaitingFor(alias);
                  // A trial that failed brings no answer: stop asking after two minutes.
                  window.setTimeout(() => setWaitingFor(null), 120_000);
                }}
              />
            )}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

function CallsTable({ task, canConfigure }: { task: string; canConfigure: boolean }) {
  const calls = useAiCalls(task);
  const [open, setOpen] = useState<number | null>(null);
  const items: AiCall[] = calls.data?.pages.flatMap((page) => page.items) ?? [];

  if (calls.isError) {
    return (
      <p role="alert" className="text-sm text-destructive">
        {calls.error.message}
      </p>
    );
  }
  if (calls.isSuccess && items.length === 0) {
    return <p className="text-sm text-muted-foreground">No calls yet.</p>;
  }
  return (
    <>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>When</TableHead>
            <TableHead>How it ended</TableHead>
            <TableHead className="text-right">Tokens</TableHead>
            <TableHead className="text-right">Cost</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.map((call) => (
            <TableRow key={call.id}>
              <TableCell>
                <Button variant="link" className="h-auto px-0" onClick={() => setOpen(call.id)}>
                  {formatInstant(call.created_at)}
                </Button>
              </TableCell>
              <TableCell>
                <OutcomeBadge outcome={call.outcome} />
              </TableCell>
              <TableCell className="text-right tabular-nums">
                {tokens(call.input_tokens + call.cache_read_tokens + call.cache_write_tokens)} /{" "}
                {tokens(call.output_tokens)}
              </TableCell>
              <TableCell className="text-right tabular-nums">{usd(call.cost_usd)}</TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {calls.hasNextPage && (
        <Button
          variant="outline"
          size="sm"
          disabled={calls.isFetchingNextPage}
          onClick={() => void calls.fetchNextPage()}
        >
          Older calls
        </Button>
      )}
      <CallDialog id={open} onClose={() => setOpen(null)} canConfigure={canConfigure} />
    </>
  );
}

function shownValue(value: unknown): string {
  if (value === null || value === undefined) return "the default";
  return String(value);
}

/** The audit trail: each change of a setting, newest last. */
export function Changes({ changes }: { changes: Change[] }) {
  return (
    <ul className="flex flex-col text-sm">
      {changes.map((change) => (
        <li key={`${change.changed_at}-${change.key}-${change.field}`} className="flex justify-between gap-2 border-b py-1">
          <span>
            {change.field}: {shownValue(change.before)} → {shownValue(change.after)}
          </span>
          <span className="text-muted-foreground">{formatInstant(change.changed_at)}</span>
        </li>
      ))}
    </ul>
  );
}

/** What only the owner sees: the task's model, effort and pause, and judging again. */
function OwnerSettings({ name }: { name: string }) {
  const settings = useAiSettings(true);
  const task = settings.data?.tasks.find((entry) => entry.name === name);
  return (
    <Card>
      <CardHeader>
        <CardTitle>Settings</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {settings.isError && (
          <p role="alert" className="text-sm text-destructive">
            {settings.error.message}
          </p>
        )}
        {settings.data && task ? (
          <TaskSettings key={`${task.alias}-${task.effort}`} settings={settings.data} task={task} />
        ) : (
          !settings.isError && <p className="text-sm text-muted-foreground">Loading…</p>
        )}
        {name === "fit-judge" && (
          <section className="flex flex-col gap-2 border-t pt-3">
            <h3 className="text-sm font-medium">Judge again with the model set now</h3>
            <RejudgeCard />
          </section>
        )}
      </CardContent>
    </Card>
  );
}

export function AiTaskPage() {
  const { task: name = "" } = useParams();
  const overview = useAiOverview();
  const history = useAiHistory(name);
  const task = overview.data?.tasks.find((entry) => entry.name === name);

  if (overview.isPending) return <p className="p-4 text-sm text-muted-foreground">Loading…</p>;
  if (overview.isError || !task) {
    return (
      <p role="alert" className="p-4 text-sm">
        {overview.error?.message ?? "No such model task."}
      </p>
    );
  }
  const errors = Object.entries(task.last_month.errors);

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4 p-4">
      <Link className="text-sm underline" to="/operations/ai">
        ← AI usage
      </Link>
      <h1 className="font-heading text-lg font-semibold">{task.label}</h1>
      <p className="text-sm text-muted-foreground">{task.purpose}</p>
      <p className="text-sm">
        Asks <span className="font-medium">{task.model}</span> through the gateway's{" "}
        <code className="text-xs">{task.alias}</code>
        {task.effort && <>, at {task.effort} effort</>}.{" "}
        {task.operations.length
          ? `Called by ${task.operations.join(", ")}.`
          : "Called only when you ask for it."}
      </p>
      <Card>
        <CardContent className="grid gap-4 pt-4 sm:grid-cols-2">
          <Figures title="Last 24 hours" totals={task.last_day} />
          <Figures title="Last 30 days" totals={task.last_month} />
        </CardContent>
      </Card>
      {errors.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Why calls failed, last 30 days</CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="text-sm">
              {errors.map(([reason, count]) => (
                <li key={reason} className="flex justify-between border-b py-1">
                  <span>{reason}</span>
                  <span className="tabular-nums">{count}</span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      )}
      {overview.data.can_configure && task.configurable && <OwnerSettings name={name} />}
      <Card>
        <CardHeader>
          <CardTitle>The last 30 days</CardTitle>
        </CardHeader>
        <CardContent>
          {history.data ? (
            <DailyCharts days={history.data.days} changes={history.data.changes} />
          ) : (
            <p className="text-sm text-muted-foreground">{history.isError ? history.error.message : "Loading…"}</p>
          )}
        </CardContent>
      </Card>
      {history.data && history.data.changes.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Changes to this task</CardTitle>
          </CardHeader>
          <CardContent>
            <Changes changes={history.data.changes} />
          </CardContent>
        </Card>
      )}
      <Card>
        <CardHeader>
          <CardTitle>Calls</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-2">
          <CallsTable task={name} canConfigure={overview.data.can_configure} />
        </CardContent>
      </Card>
    </div>
  );
}
