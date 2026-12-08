import { ChevronRightIcon, HistoryIcon } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useParams } from "react-router";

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
import { EffortWarning } from "@/components/ai/EffortWarning";
import { RejudgeCard } from "@/components/ai/RejudgeCard";
import { TaskSettings } from "@/components/ai/TaskSettings";
import { Tag } from "@/components/common/Tag";
import { Page, PageHeader, Section } from "@/components/layout/Page";
import { EmptyState, ErrorAlert, FormError, Loading, PageLoading } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { errorHint, originLabel, OUTCOME_LABELS, perDayText, percent, seconds, tokens, usd } from "@/lib/ai";
import { formatInstant } from "@/lib/dates";

/** A trial the owner sent: the model it asked for and at what effort. */
type Trial = { alias: string; effort: string };

/** A table that runs to the edges of its card, its first and last columns in line with the
 * card's title. */
const FLUSH_TABLE =
  "[&_td:first-child]:pl-4 [&_td:last-child]:pr-4 [&_th:first-child]:pl-4 [&_th:last-child]:pr-4";

function figureRows(totals: Totals): [string, string][] {
  return [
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
}

/** The day and the month side by side, one measure a row, so the two read as a comparison. */
function Figures({ periods }: { periods: { title: string; totals: Totals }[] }) {
  const columns = periods.map((period) => figureRows(period.totals));
  const labels = columns[0]?.map(([label]) => label) ?? [];
  return (
    <div className="overflow-x-auto rounded-xl border bg-card shadow-xs">
      <table className="w-full text-sm tabular-nums">
        <thead className="bg-muted/50 dark:bg-muted/30">
          <tr>
            <td className="px-4 py-2.5" />
            {periods.map((period) => (
              <th key={period.title} scope="col" className="px-4 py-2.5 text-right text-xs font-medium text-muted-foreground">
                {period.title}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {labels.map((label, row) => (
            <tr key={label} className="border-t">
              <th scope="row" className="px-4 py-2 text-left font-normal whitespace-nowrap text-muted-foreground">
                {label}
              </th>
              {columns.map((rows, column) => (
                <td key={periods[column]?.title} className="px-4 py-2 text-right font-medium whitespace-nowrap">
                  {rows[row]?.[1]}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function OutcomeBadge({ outcome }: { outcome: string }) {
  const tone = outcome === "ok" ? "success" : outcome === "duplicate" ? "neutral" : "danger";
  return <Tag tone={tone}>{OUTCOME_LABELS[outcome] ?? outcome}</Tag>;
}

/** Text from a model or a posting, in a quiet box: as text, never as markup. */
const TEXT_BOX =
  "max-h-80 overflow-auto rounded-lg border bg-muted/50 p-3 font-mono text-xs leading-relaxed break-words whitespace-pre-wrap";

function Disclosure({ summary, open, children }: { summary: ReactNode; open?: boolean; children: ReactNode }) {
  return (
    <details className="group text-xs" open={open}>
      <summary className="inline-flex w-fit list-none items-center gap-1 rounded-md font-medium outline-none hover:text-primary focus-visible:ring-3 focus-visible:ring-ring/50 [&::-webkit-details-marker]:hidden">
        <ChevronRightIcon className="size-3.5 text-muted-foreground group-open:rotate-90" aria-hidden="true" />
        {summary}
      </summary>
      <div className="mt-2">{children}</div>
    </details>
  );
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
    <section className="flex flex-col gap-2">
      <h3 className="text-sm font-semibold">What was sent</h3>
      <p className="text-xs leading-relaxed">
        <span className={prompt.status === "identical" ? "" : "text-destructive"}>{SENT_STATUS[prompt.status]}</span>{" "}
        {prompt.note && <span className="text-muted-foreground">{prompt.note}</span>}
      </p>
      {shown && (
        <>
          <Disclosure summary={<>Instructions{prompt.output && ` (answer asked for: ${prompt.output})`}</>}>
            <pre className={TEXT_BOX}>{prompt.system}</pre>
          </Disclosure>
          <Disclosure summary="Content" open>
            <pre className={TEXT_BOX}>{prompt.content}</pre>
          </Disclosure>
        </>
      )}
    </section>
  );
}

function Answer({ response }: { response: unknown }) {
  // A model's answer, as the app checked and stored it: text, never markup.
  return (
    <pre className={TEXT_BOX}>{JSON.stringify(response, null, 2)}</pre>
  );
}

/** Which model and effort an answer came from, for the heading over it. */
function answeredBy(answer: { model: string; alias: string; effort: string }): string {
  const model = answer.model || answer.alias;
  return answer.effort ? `${model} · effort ${answer.effort}` : model;
}

/** The owner sends this call's input to another model, at an effort of their choosing, a real
 * call, after saying so. */
function TryElsewhere({
  call,
  aliases,
  efforts,
  defaultEffort,
  maxTokens,
  onSent,
}: {
  call: AiCallDetail;
  aliases: { alias: string; model: string }[];
  efforts: string[];
  defaultEffort: string;
  maxTokens: number | undefined;
  onSent: (sent: Trial) => void;
}) {
  const tryCall = useTryCall();
  const [alias, setAlias] = useState(aliases.find((entry) => entry.alias !== call.alias)?.alias ?? "");
  const [effort, setEffort] = useState(defaultEffort);
  const [confirming, setConfirming] = useState(false);
  const model = aliases.find((entry) => entry.alias === alias)?.model ?? alias;
  const cost = call.trial_costs[alias];
  return (
    <section className="flex flex-col gap-3 border-t pt-4">
      <h3 className="text-sm font-semibold">Try it on another model</h3>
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
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="try-effort">Effort</Label>
          <NativeSelect
            id="try-effort"
            value={effort}
            onChange={(event) => {
              setEffort(event.target.value);
              setConfirming(false);
            }}
          >
            {efforts.map((value) => (
              <NativeSelectOption key={value} value={value}>
                {value}
                {value === call.effort ? ", as this call" : ""}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
        {!confirming && (
          <Button variant="outline" disabled={!alias} onClick={() => setConfirming(true)}>
            Send to {model}…
          </Button>
        )}
      </div>
      <EffortWarning effort={effort} maxTokens={maxTokens} />
      {confirming && (
        <div className="flex flex-col gap-3 rounded-lg border bg-muted/40 p-3 text-xs">
          <p className="leading-relaxed">
            This is a real call, paid for and counted in your daily limit: about {usd(cost)} with {model} at effort{" "}
            {effort}, judged from this call's tokens; another effort writes more or fewer. What the app uses does not
            change.
          </p>
          <div className="flex gap-2">
            <Button
              size="sm"
              disabled={tryCall.isPending}
              onClick={() =>
                tryCall.mutate(
                  { id: call.id, alias, effort },
                  {
                    onSuccess: () => {
                      setConfirming(false);
                      onSent({ alias, effort });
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
      {tryCall.isError && <FormError className="text-xs">{tryCall.error.message}</FormError>}
    </section>
  );
}

/** One call: what it was about, how it ended, what it cost, what was sent and what came back. */
function CallDialog({ id, onClose, canConfigure }: { id: number | null; onClose: () => void; canConfigure: boolean }) {
  const [waitingFor, setWaitingFor] = useState<Trial | null>(null);
  const detail = useAiCall(id, waitingFor !== null);
  const call = detail.data;
  const settings = useAiSettings(canConfigure && id !== null);
  const arrived = call?.alternatives.some(
    (other) => other.alias === waitingFor?.alias && other.effort === waitingFor.effort,
  );
  const callTask = settings.data?.tasks.find((task) => task.name === call?.task);
  const taskEffort = callTask?.effort ?? "";
  if (waitingFor !== null && arrived) setWaitingFor(null);
  const triable = call && (call.prompt.status === "identical" || call.prompt.status === "changed");
  return (
    <Dialog open={id !== null} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Call {id}</DialogTitle>
          <DialogDescription>{call ? formatInstant(call.created_at) : "Loading…"}</DialogDescription>
        </DialogHeader>
        {detail.isError && <ErrorAlert>{detail.error.message}</ErrorAlert>}
        {call && (
          <div className="flex min-w-0 flex-col gap-5 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <OutcomeBadge outcome={call.outcome} />
              {call.error && <span className="text-xs text-muted-foreground">Reason: {call.error}</span>}
            </div>
            {errorHint(call.error) && <p className="leading-relaxed text-destructive">{errorHint(call.error)}</p>}
            <dl className="grid gap-x-6 text-xs sm:grid-cols-2">
              {(
                [
                  ["Model", call.model || "—"],
                  ["Effort", call.effort || "not recorded"],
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
                <div key={label} className="flex justify-between gap-3 border-b py-1.5">
                  <dt className="text-muted-foreground">{label}</dt>
                  <dd className="min-w-0 text-right font-medium break-words tabular-nums">{value}</dd>
                </div>
              ))}
            </dl>
            <Sent prompt={call.prompt} />
            <section className="flex flex-col gap-2">
              <h3 className="text-sm font-semibold">What came back</h3>
              {call.alternatives.length === 0 ? (
                call.response ? (
                  <Answer response={call.response} />
                ) : (
                  <p className="text-xs text-muted-foreground">Nothing usable came back: see how it ended above.</p>
                )
              ) : (
                <div className="grid gap-3 sm:grid-cols-2">
                  <div className="flex min-w-0 flex-col gap-1.5">
                    <span className="text-xs font-medium">This call · {answeredBy(call)}</span>
                    {call.response ? <Answer response={call.response} /> : <p className="text-xs">Nothing usable.</p>}
                  </div>
                  {call.alternatives.map((other) => (
                    <div key={other.id} className="flex min-w-0 flex-col gap-1.5">
                      <span className="text-xs font-medium">
                        {answeredBy(other)} · {usd(other.cost_usd)}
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
                Waiting for {waitingFor.alias} at effort {waitingFor.effort} to answer… A call that fails is listed
                with the others.
              </p>
            )}
            {canConfigure && triable && settings.data && (
              <TryElsewhere
                call={call}
                aliases={settings.data.aliases}
                efforts={settings.data.efforts}
                defaultEffort={call.effort || taskEffort}
                maxTokens={callTask?.max_tokens}
                onSent={(sent) => {
                  setWaitingFor(sent);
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
      <div className="px-4">
        <ErrorAlert>{calls.error.message}</ErrorAlert>
      </div>
    );
  }
  if (calls.isSuccess && items.length === 0) {
    return (
      <div className="px-4">
        <EmptyState icon={HistoryIcon} title="No calls yet" className="py-8" />
      </div>
    );
  }
  if (calls.isPending) {
    return <Loading className="px-4" />;
  }
  return (
    <>
      <Table className={FLUSH_TABLE}>
        <TableHeader>
          <TableRow className="border-t bg-muted/50 hover:bg-muted/50 dark:bg-muted/30">
            <TableHead className="h-9 text-xs font-medium text-muted-foreground">When</TableHead>
            <TableHead className="h-9 text-xs font-medium text-muted-foreground">How it ended</TableHead>
            <TableHead className="h-9 text-right text-xs font-medium text-muted-foreground">Tokens</TableHead>
            <TableHead className="h-9 text-right text-xs font-medium text-muted-foreground">Cost</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.map((call) => (
            <TableRow key={call.id}>
              <TableCell>
                <Button variant="link" className="h-auto px-0 tabular-nums" onClick={() => setOpen(call.id)}>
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
        <div className="px-4">
          <Button
            variant="outline"
            size="sm"
            disabled={calls.isFetchingNextPage}
            onClick={() => void calls.fetchNextPage()}
          >
            Older calls
          </Button>
        </div>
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
    <ul className="flex flex-col divide-y text-sm">
      {changes.map((change) => (
        <li
          key={`${change.changed_at}-${change.key}-${change.field}`}
          className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 py-2 first:pt-0 last:pb-0"
        >
          <span className="min-w-0 break-words">
            {change.field}: {shownValue(change.before)} → {shownValue(change.after)}
          </span>
          <span className="text-xs text-muted-foreground tabular-nums">{formatInstant(change.changed_at)}</span>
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
    <Section title="Settings" contentClassName="flex flex-col gap-5">
      {settings.isError && <ErrorAlert>{settings.error.message}</ErrorAlert>}
      {settings.data && task ? (
        <TaskSettings key={`${task.alias}-${task.effort}`} settings={settings.data} task={task} />
      ) : (
        !settings.isError && <Loading />
      )}
      {name === "fit-judge" && (
        <section className="flex flex-col gap-3 border-t pt-5">
          <h3 className="text-sm font-semibold">Judge again with the model set now</h3>
          <RejudgeCard />
        </section>
      )}
    </Section>
  );
}

export function AiTaskPage() {
  const { task: name = "" } = useParams();
  const overview = useAiOverview();
  const history = useAiHistory(name);
  const task = overview.data?.tasks.find((entry) => entry.name === name);

  if (overview.isPending) return <PageLoading />;
  if (overview.isError || !task) {
    return (
      <Page width="narrow">
        <ErrorAlert>{overview.error?.message ?? "No such model task."}</ErrorAlert>
      </Page>
    );
  }
  const errors = Object.entries(task.last_month.errors);

  return (
    <Page width="narrow">
      <PageHeader
        back={{ to: "/operations/ai", label: "AI usage" }}
        title={task.label}
        description={
          <>
            <p>{task.purpose}</p>
            <p>
              Asks <span className="font-medium text-foreground">{task.model}</span> through the gateway's{" "}
              <code className="rounded bg-muted px-1 py-0.5 font-mono text-xs whitespace-nowrap text-foreground">{task.alias}</code>
              {task.effort && <>, at {task.effort} effort</>}.{" "}
              {task.operations.length
                ? `Called by ${task.operations.join(", ")}.`
                : "Called only when you ask for it."}
            </p>
            {task.per_day.length > 0 && (
              <p>
                In the last 24 hours, against its own daily limit:{" "}
                {task.per_day
                  .map((entry) => `${originLabel(entry.origin).toLowerCase()}, ${perDayText(entry)}`)
                  .join("; ")}
                .
              </p>
            )}
          </>
        }
      />
      <Figures
        periods={[
          { title: "Last 24 hours", totals: task.last_day },
          { title: "Last 30 days", totals: task.last_month },
        ]}
      />
      {errors.length > 0 && (
        <Section title="Why calls failed, last 30 days">
          <ul className="flex flex-col divide-y text-sm">
            {errors.map(([reason, count]) => (
              <li key={reason} className="flex justify-between gap-4 py-2 first:pt-0 last:pb-0">
                <span className="min-w-0 break-words">{reason}</span>
                <span className="font-medium tabular-nums">{count}</span>
              </li>
            ))}
          </ul>
        </Section>
      )}
      {overview.data.can_configure && task.configurable && <OwnerSettings name={name} />}
      <Section title="The last 30 days">
        {history.data ? (
          <DailyCharts days={history.data.days} changes={history.data.changes} />
        ) : history.isError ? (
          <ErrorAlert>{history.error.message}</ErrorAlert>
        ) : (
          <Loading />
        )}
      </Section>
      {history.data && history.data.changes.length > 0 && (
        <Section title="Changes to this task">
          <Changes changes={history.data.changes} />
        </Section>
      )}
      <Section title="Calls" contentClassName="flex flex-col gap-3 px-0">
        <CallsTable task={name} canConfigure={overview.data.can_configure} />
      </Section>
    </Page>
  );
}
