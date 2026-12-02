import { Link } from "react-router";

import { useAiOverview } from "@/api/ai";
import { type SourceStatus, type TaskStatus, useOperations } from "@/api/operations";
import { Meter } from "@/components/ai/Meter";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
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
  if (task.overdue) return <Badge variant="destructive">Overdue</Badge>;
  if (task.last_outcome === "error") return <Badge variant="destructive">Failed</Badge>;
  return <Badge variant="secondary">Running</Badge>;
}

function SourceState({ source }: { source: SourceStatus }) {
  if (source.paused) return <Badge variant="destructive">Paused</Badge>;
  if (source.last_outcome && source.last_outcome !== "ok" && source.last_outcome !== "running") {
    return <Badge variant="destructive">Last reading failed</Badge>;
  }
  return <Badge variant="secondary">Being read</Badge>;
}

/** The work that calls a model, first: it is the work that costs money. */
function AiSummary() {
  const overview = useAiOverview();
  if (!overview.data) return null;
  const { last_day: day, limits, tasks } = overview.data;
  const failing = tasks.filter((task) => task.last_day.failed > 0);
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          Model calls, last 24 hours: {day.calls}, {usd(day.cost_usd)}
        </CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-3 text-sm">
        <Meter label="Your calls that reached the model" used={limits.daily_calls_used} of={limits.daily_calls} />
        {failing.length > 0 && (
          <p>
            Failed calls today in:{" "}
            {failing.map((task, index) => (
              <span key={task.name}>
                {index > 0 && ", "}
                <Link className="underline" to={`/operations/ai/${task.name}`}>
                  {task.label}
                </Link>{" "}
                ({task.last_day.failed})
              </span>
            ))}
          </p>
        )}
        <Link className="underline" to="/operations/ai">
          Every model task, its calls and its settings
        </Link>
      </CardContent>
    </Card>
  );
}

export function OperationsPage() {
  const operations = useOperations();

  if (operations.isPending) return <p className="p-4 text-sm text-muted-foreground">Loading…</p>;
  if (operations.isError) {
    return (
      <p role="alert" className="p-4 text-sm">
        {operations.error.message}
      </p>
    );
  }
  const { tasks, sources } = operations.data;

  return (
    <div className="mx-auto flex w-full max-w-4xl flex-col gap-4 p-4">
      <h1 className="font-heading text-lg font-semibold">Operations</h1>
      <AiSummary />
      <Card>
        <CardHeader>
          <CardTitle>Sources</CardTitle>
        </CardHeader>
        <CardContent className="text-sm">
          {sources.length === 0 ? (
            <p className="text-muted-foreground">No source has been read yet.</p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Source</TableHead>
                  <TableHead>State</TableHead>
                  <TableHead>Last reading</TableHead>
                  <TableHead>Last day</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {sources.map((source) => (
                  <TableRow key={source.source}>
                    <TableCell className="font-medium">{SOURCE_LABELS[source.source]}</TableCell>
                    <TableCell className="whitespace-normal">
                      <SourceState source={source} />
                      {source.paused && (
                        <p className="mt-1 text-xs text-muted-foreground">
                          {PAUSE_REASONS[source.pause_reason] ?? "it is not answering as expected"};
                          tried again after {formatInstant(source.paused_until)}
                        </p>
                      )}
                    </TableCell>
                    <TableCell>
                      {formatInstant(source.last_run_at) || "Never"}
                      {source.last_error && (
                        <span className="text-muted-foreground"> ({source.last_error})</span>
                      )}
                    </TableCell>
                    <TableCell>
                      {source.runs_last_day} reading(s), {source.failures_last_day} not ok
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Scheduled work</CardTitle>
        </CardHeader>
        <CardContent className="text-sm">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Task</TableHead>
                <TableHead>State</TableHead>
                <TableHead>Every</TableHead>
                <TableHead>Last success</TableHead>
                <TableHead>Last day</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {tasks.map((task) => (
                <TableRow key={task.name}>
                  <TableCell className="font-medium">
                    {task.name}
                    {task.model_tasks.length > 0 && (
                      <span className="ml-2 inline-flex flex-wrap gap-1">
                        {task.model_tasks.map((model) => (
                          <Link key={model} to={`/operations/ai/${model}`} aria-label={`Model calls: ${model}`}>
                            <Badge variant="outline">AI · {model}</Badge>
                          </Link>
                        ))}
                      </span>
                    )}
                  </TableCell>
                  <TableCell>
                    <TaskState task={task} />
                  </TableCell>
                  <TableCell>{every(task.interval_seconds)}</TableCell>
                  <TableCell>
                    {formatInstant(task.last_success_at) || "Never"}
                    {task.last_error && (
                      <span className="text-muted-foreground"> ({task.last_error})</span>
                    )}
                  </TableCell>
                  <TableCell>
                    {task.runs_last_day} run(s), {task.failures_last_day} failed
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </div>
  );
}
