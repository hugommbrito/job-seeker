import { ArrowRightIcon } from "lucide-react";
import { Link } from "react-router";

import { useAiOverview } from "@/api/ai";
import { type SourceStatus, type TaskStatus, useOperations } from "@/api/operations";
import { Meter } from "@/components/ai/Meter";
import { Tag } from "@/components/common/Tag";
import { Page, PageHeader, Section } from "@/components/layout/Page";
import { ErrorAlert, PageLoading } from "@/components/layout/States";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { usd } from "@/lib/ai";
import { formatInstant } from "@/lib/dates";

/** A table that runs to the edges of its card: the first and last columns line up with the
 * card's title, and the header row is a quiet band. */
const FLUSH_TABLE =
  "[&_td:first-child]:pl-4 [&_td:last-child]:pr-4 [&_th:first-child]:pl-4 [&_th:last-child]:pr-4 [&_td]:py-2.5 [&_td]:align-top";
const HEAD_ROW = "border-t bg-muted/50 hover:bg-muted/50 dark:bg-muted/30";
const HEAD = "h-9 text-xs font-medium text-muted-foreground";

const SOURCE_LABELS: Record<SourceStatus["source"], string> = {
  greenhouse: "Greenhouse",
  lever: "Lever",
  ashby: "Ashby",
  adzuna: "Adzuna",
  overpass: "OpenStreetMap (transit stops)",
  nominatim: "OpenStreetMap (office addresses)",
};

const PAUSE_REASONS: Record<string, string> = {
  http_429: "it answered 429, too many requests",
  http_403: "it answered 403, refused",
  failures: "it failed three times in a row",
};

function every(seconds: number): string {
  if (seconds % 3600 === 0) return `${seconds / 3600} h`;
  return `${Math.round(seconds / 60)} min`;
}

function TaskState({ task }: { task: TaskStatus }) {
  if (task.overdue) return <Tag tone="danger">Overdue</Tag>;
  if (task.last_outcome === "error") return <Tag tone="danger">Failed</Tag>;
  return <Tag tone="success">Running</Tag>;
}

function SourceState({ source }: { source: SourceStatus }) {
  // A pause is the app keeping its word to a source that asked it to wait: it resumes by itself.
  if (source.paused) return <Tag tone="warning">Paused</Tag>;
  if (source.last_outcome && source.last_outcome !== "ok" && source.last_outcome !== "running") {
    return <Tag tone="danger">Last reading failed</Tag>;
  }
  return <Tag tone="success">Being read</Tag>;
}

/** The work that calls a model, first: it is the work that costs money. */
function AiSummary() {
  const overview = useAiOverview();
  if (!overview.data) return null;
  const { last_day: day, limits, tasks } = overview.data;
  const failing = tasks.filter((task) => task.last_day.failed > 0);
  return (
    <Section
      title={
        <>
          Model calls, last 24 hours: {day.calls}, {usd(day.cost_usd)}
        </>
      }
      contentClassName="grid gap-x-8 gap-y-4 text-sm md:grid-cols-[minmax(0,20rem)_1fr] md:items-end"
    >
      <Meter label="Your calls that reached the model" used={limits.daily_calls_used} of={limits.daily_calls} />
      <div className="flex flex-col gap-2">
        {failing.length > 0 && (
          <p className="leading-relaxed">
            Failed calls today in:{" "}
            {failing.map((task, index) => (
              <span key={task.name}>
                {index > 0 && ", "}
                <Link className="link" to={`/operations/ai/${task.name}`}>
                  {task.label}
                </Link>{" "}
                <span className="tabular-nums">({task.last_day.failed})</span>
              </span>
            ))}
          </p>
        )}
        <Link className="link inline-flex w-fit items-center gap-1.5" to="/operations/ai">
          Every model task, its calls and its settings
          <ArrowRightIcon className="size-4" aria-hidden="true" />
        </Link>
      </div>
    </Section>
  );
}

export function OperationsPage() {
  const operations = useOperations();

  if (operations.isPending) return <PageLoading />;
  if (operations.isError) {
    return (
      <Page>
        <PageHeader title="Operations" />
        <ErrorAlert>{operations.error.message}</ErrorAlert>
      </Page>
    );
  }
  const { tasks, sources } = operations.data;

  return (
    <Page>
      <PageHeader title="Operations" />
      <AiSummary />
      <Section title="Sources" contentClassName={sources.length === 0 ? "text-sm" : "px-0 text-sm"}>
        {sources.length === 0 ? (
          <p className="text-muted-foreground">No source has been read yet.</p>
        ) : (
          <Table className={FLUSH_TABLE}>
            <TableHeader>
              <TableRow className={HEAD_ROW}>
                <TableHead className={HEAD}>Source</TableHead>
                <TableHead className={HEAD}>State</TableHead>
                <TableHead className={HEAD}>Last reading</TableHead>
                <TableHead className={`${HEAD} text-right`}>Last day</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {sources.map((source) => (
                <TableRow key={source.source}>
                  <TableCell className="font-medium">{SOURCE_LABELS[source.source]}</TableCell>
                  <TableCell className="min-w-48 whitespace-normal">
                    <SourceState source={source} />
                    {source.paused && (
                      <p className="mt-1.5 max-w-xs text-xs leading-relaxed text-muted-foreground">
                        {PAUSE_REASONS[source.pause_reason] ?? "it is not answering as expected"};
                        tried again after {formatInstant(source.paused_until)}
                      </p>
                    )}
                  </TableCell>
                  <TableCell className="tabular-nums">
                    {formatInstant(source.last_run_at) || "Never"}
                    {source.last_error && (
                      <span className="text-muted-foreground"> ({source.last_error})</span>
                    )}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {source.runs_last_day} reading(s), {source.failures_last_day} not ok
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </Section>
      <Section title="Scheduled work" contentClassName="px-0 text-sm">
        <Table className={FLUSH_TABLE}>
          <TableHeader>
            <TableRow className={HEAD_ROW}>
              <TableHead className={HEAD}>Task</TableHead>
              <TableHead className={HEAD}>State</TableHead>
              <TableHead className={`${HEAD} text-right`}>Every</TableHead>
              <TableHead className={HEAD}>Last success</TableHead>
              <TableHead className={`${HEAD} text-right`}>Last day</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {tasks.map((task) => (
              <TableRow key={task.name}>
                <TableCell>
                  <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                    <span className="font-mono text-xs leading-5 font-medium">{task.name}</span>
                    {task.model_tasks.length > 0 && (
                      <span className="inline-flex flex-wrap gap-1">
                        {task.model_tasks.map((model) => (
                          <Link
                            key={model}
                            to={`/operations/ai/${model}`}
                            aria-label={`Model calls: ${model}`}
                            className="rounded-full outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
                          >
                            <Tag tone="brand" className="hover:bg-primary/15">
                              AI · {model}
                            </Tag>
                          </Link>
                        ))}
                      </span>
                    )}
                  </span>
                </TableCell>
                <TableCell>
                  <TaskState task={task} />
                </TableCell>
                <TableCell className="text-right tabular-nums">{every(task.interval_seconds)}</TableCell>
                <TableCell className="tabular-nums">
                  {formatInstant(task.last_success_at) || "Never"}
                  {task.last_error && (
                    <span className="text-muted-foreground"> ({task.last_error})</span>
                  )}
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {task.runs_last_day} run(s), {task.failures_last_day} failed
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </Section>
    </Page>
  );
}
