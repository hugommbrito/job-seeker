import { Link } from "react-router";

import { type AiTask, useAiOverview } from "@/api/ai";
import { BudgetLine, LimitsEditor } from "@/components/ai/BudgetCard";
import { Meter } from "@/components/ai/Meter";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { percent, usd } from "@/lib/ai";

function TaskRow({ task }: { task: AiTask }) {
  const day = task.last_day;
  return (
    <li className="flex flex-col gap-1 rounded-lg border p-3 text-sm">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <Link className="font-medium underline-offset-2 hover:underline" to={`/operations/ai/${task.name}`}>
          {task.label}
        </Link>
        <span className="text-xs text-muted-foreground">
          {task.model}
          {task.effort && ` · ${task.effort} effort`}
          {task.paused && (
            <Badge variant="destructive" className="ml-2">
              Paused
            </Badge>
          )}
        </span>
      </div>
      <p className="text-xs text-muted-foreground">{task.purpose}</p>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-0.5 text-xs sm:grid-cols-4">
        <div>
          <dt className="text-muted-foreground">Last 24 h</dt>
          <dd className="tabular-nums">
            {day.answered} answered
            {day.failed > 0 && `, ${day.failed} failed`}
            {day.not_sent > 0 && `, ${day.not_sent} not sent`}
          </dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Cost, 24 h</dt>
          <dd className="tabular-nums">{usd(day.cost_usd)}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">Per answer, 30 days</dt>
          <dd className="tabular-nums">{usd(task.last_month.cost_per_answer)}</dd>
        </div>
        <div>
          <dt className="text-muted-foreground">From the cache, 30 days</dt>
          <dd className="tabular-nums">{percent(task.last_month.cache_hit_rate)}</dd>
        </div>
      </dl>
    </li>
  );
}

export function AiPage() {
  const overview = useAiOverview();

  if (overview.isPending) return <p className="p-4 text-sm text-muted-foreground">Loading…</p>;
  if (overview.isError) {
    return (
      <p role="alert" className="p-4 text-sm">
        {overview.error.message}
      </p>
    );
  }
  const { limits, tasks, last_day: day, budget, can_configure: canConfigure } = overview.data;

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4 p-4">
      <h1 className="font-heading text-lg font-semibold">AI usage</h1>
      <p className="text-sm text-muted-foreground">
        Your own model calls: what each task is for, how its calls ended and what they cost.
        Nobody else's calls are counted here, and nobody else sees yours.
      </p>
      <Card>
        <CardHeader>
          <CardTitle>
            Last 24 hours: {day.calls} call(s), {usd(day.cost_usd)}
          </CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          <Meter label="Calls that reached the model" used={limits.daily_calls_used} of={limits.daily_calls} />
          <Meter label="Emails read" used={limits.mail_reads_used} of={limits.mail_reads} />
          <p className="text-xs text-muted-foreground">
            {limits.judged_per_day === null
              ? "No postings are judged until your ranking settings are fixed in Settings."
              : `Up to ${limits.judged_per_day} postings are judged a day (Settings → Ranking).`}{" "}
            A call over a limit is not sent; what it was for waits for the next day.
          </p>
          <BudgetLine budget={budget ?? null} />
          {canConfigure && (
            <details className="text-sm">
              <summary className="cursor-pointer text-muted-foreground">Change the daily limits</summary>
              <div className="mt-2">
                <LimitsEditor />
              </div>
            </details>
          )}
        </CardContent>
      </Card>
      <ul className="flex flex-col gap-2">
        {tasks.map((task) => (
          <TaskRow key={task.name} task={task} />
        ))}
      </ul>
    </div>
  );
}
