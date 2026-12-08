import { ChevronRightIcon } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { type AiTask, useAiOverview } from "@/api/ai";
import { BudgetLine, LimitsEditor } from "@/components/ai/BudgetCard";
import { Dashboard } from "@/components/ai/Dashboard";
import { Meter } from "@/components/ai/Meter";
import { Tag } from "@/components/common/Tag";
import { Page, PageHeader } from "@/components/layout/Page";
import { ErrorAlert, PageLoading } from "@/components/layout/States";
import { type Kept, keptForAsked, keptText, originLabel, percent, perDayText, usd } from "@/lib/ai";

const DESCRIPTION =
  "Your own model calls: what each task is for, how its calls ended and what they cost. Nobody else's calls are counted here, and nobody else sees yours.";

/** One figure of the dashboard, on its own raised tile. */
function Tile({ children }: { children: ReactNode }) {
  return <div className="flex flex-col gap-2 rounded-xl border bg-card p-4 shadow-xs">{children}</div>;
}

function Figure({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-0.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-sm font-medium tabular-nums">{children}</dd>
    </div>
  );
}

/** How many of the day's calls the schedule can never use, so that they stay for what a person
 * asks for in the evening: an application's analysis, a CV, a letter. */
function KeptForAsked({ daily, kept }: { daily: number; kept: Kept }) {
  const label = "Calls kept for what you ask";
  return (
    <div className="flex flex-col gap-2">
      <span className="text-xs font-medium text-muted-foreground">{label}</span>
      <span className="flex flex-wrap items-baseline gap-x-1.5 tabular-nums">
        {"kept" in kept && kept.kept > 0 ? (
          <>
            <span className="font-heading text-2xl font-semibold tracking-tight">{kept.kept}</span>{" "}
            <span className="text-sm text-muted-foreground">of {daily}</span>
          </>
        ) : (
          <span className="font-heading text-2xl font-semibold tracking-tight">None</span>
        )}
      </span>
      <p className="text-xs leading-relaxed text-muted-foreground">{keptText(daily, kept)}</p>
    </div>
  );
}

function TaskRow({ task }: { task: AiTask }) {
  const day = task.last_day;
  return (
    <li className="flex flex-col gap-4 rounded-xl border bg-card p-4 shadow-xs">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-1.5">
        <div className="flex min-w-0 flex-1 basis-72 flex-col gap-1">
          <span className="flex flex-wrap items-center gap-2">
            <Link
              className="group/title rounded-sm font-heading font-semibold underline-offset-4 outline-none hover:text-primary hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
              to={`/operations/ai/${task.name}`}
            >
              {task.label}
              <ChevronRightIcon
                className="ml-0.5 inline size-4 align-[-3px] text-muted-foreground transition-colors group-hover/title:text-primary"
                aria-hidden="true"
              />
            </Link>
            {task.paused && <Tag tone="warning">Paused</Tag>}
          </span>
          <p className="text-sm leading-relaxed text-muted-foreground">{task.purpose}</p>
        </div>
        <span className="text-xs text-muted-foreground">
          {task.model}
          {task.effort && ` · ${task.effort} effort`}
        </span>
      </div>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-3 border-t pt-3 sm:grid-cols-3 lg:grid-cols-6">
        <Figure label="Last 24 h">
          {day.answered} answered
          {day.failed > 0 && `, ${day.failed} failed`}
          {day.not_sent > 0 && `, ${day.not_sent} not sent`}
        </Figure>
        <Figure label="Cost, 24 h">{usd(day.cost_usd)}</Figure>
        <Figure label="Per answer, 30 days">{usd(task.last_month.cost_per_answer)}</Figure>
        <Figure label="From the cache, 30 days">{percent(task.last_month.cache_hit_rate)}</Figure>
        {task.per_day.map((entry) => (
          <Figure key={entry.origin} label={`${originLabel(entry.origin)}, 24 h`}>
            {perDayText(entry)}
          </Figure>
        ))}
      </dl>
    </li>
  );
}

export function AiPage() {
  const overview = useAiOverview();

  if (overview.isPending) return <PageLoading />;
  if (overview.isError) {
    return (
      <Page>
        <PageHeader title="AI usage" description={DESCRIPTION} />
        <ErrorAlert>{overview.error.message}</ErrorAlert>
      </Page>
    );
  }
  const { limits, tasks, last_day: day, budget, can_configure: canConfigure } = overview.data;

  return (
    <Page>
      <PageHeader title="AI usage" description={DESCRIPTION} />
      <section className="flex flex-col gap-3">
        <h2 className="font-heading text-base font-semibold">
          Last 24 hours: {day.calls} {day.calls === 1 ? "call" : "calls"}, {usd(day.cost_usd)}
        </h2>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <Tile>
            <Meter label="Calls that reached the model" used={limits.daily_calls_used} of={limits.daily_calls} />
          </Tile>
          <Tile>
            <KeptForAsked daily={limits.daily_calls} kept={keptForAsked(limits.daily_calls, tasks)} />
          </Tile>
          <Tile>
            <BudgetLine budget={budget ?? null} />
          </Tile>
        </div>
        <p className="text-xs leading-relaxed text-muted-foreground">
          {limits.judged_per_day === null
            ? "No postings are judged until your ranking settings are fixed in Settings."
            : `Up to ${limits.judged_per_day} postings are judged a day (Settings → Ranking).`}{" "}
          A call over a limit, the account's or its task's own, is not sent; what it was for waits for the
          next day.
        </p>
        {canConfigure && (
          <details className="group rounded-xl border bg-card text-sm shadow-xs">
            <summary className="flex list-none items-center gap-2 rounded-xl px-4 py-3 font-medium outline-none hover:bg-muted/40 focus-visible:ring-3 focus-visible:ring-ring/50 [&::-webkit-details-marker]:hidden">
              <ChevronRightIcon className="size-4 text-muted-foreground group-open:rotate-90" aria-hidden="true" />
              Change the daily limits
            </summary>
            <div className="border-t px-4 py-4">
              <LimitsEditor />
            </div>
          </details>
        )}
      </section>
      <Dashboard />
      <section className="flex flex-col gap-3" aria-labelledby="tasks-title">
        <h2 id="tasks-title" className="font-heading text-base font-semibold">
          Each task
        </h2>
        <ul className="flex flex-col gap-3">
          {tasks.map((task) => (
            <TaskRow key={task.name} task={task} />
          ))}
        </ul>
      </section>
    </Page>
  );
}
