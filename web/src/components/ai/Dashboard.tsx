import { BarChart3Icon, ChevronRightIcon } from "lucide-react";
import { type ReactNode, useState } from "react";

import { type AiDashboard, type Totals, type UsageGroup, useAiDashboard } from "@/api/ai";
import { type Bar, BarChart, Swatch } from "@/components/ai/BarChart";
import { SegmentedTabs } from "@/components/common/SegmentedTabs";
import { Section } from "@/components/layout/Page";
import { EmptyState, ErrorAlert, Loading } from "@/components/layout/States";
import { compared, percent, reasonLabel, shortDay, tokens, usd } from "@/lib/ai";

const PERIODS = [
  { value: "7", label: "7 days" },
  { value: "30", label: "30 days" },
  { value: "90", label: "90 days" },
] as const;
type Period = (typeof PERIODS)[number]["value"];

/** Who started the work, in the dataviz palette's first two slots (index.css, --viz-*). */
const ORIGINS = [
  { key: "automatic", label: "On a schedule", color: "var(--viz-automatic)" },
  { key: "asked", label: "When you ask", color: "var(--viz-asked)" },
] as const;

const GROUPINGS = [
  { value: "task", label: "By task" },
  { value: "work", label: "By kind of work" },
  { value: "model", label: "By model" },
  { value: "origin", label: "By origin" },
] as const;
type Grouping = (typeof GROUPINGS)[number]["value"];

const MEASURES = [
  { value: "cost", label: "Cost" },
  { value: "calls", label: "Calls" },
  { value: "tokens", label: "Tokens" },
] as const;
type Measure = (typeof MEASURES)[number]["value"];

// A tick halfway to $5 is $2.5, not a rounded $3.
const dollars = (n: number) => (n === 0 ? "0" : `$${Number.isInteger(n) ? n : n.toFixed(n < 1 ? 2 : 1)}`);
const whole = (n: number) => String(Math.round(n));
const hourLabel = (hour: string) => `${hour}:00`;

function allTokens(group: UsageGroup): number {
  return group.input_tokens + group.output_tokens + group.cache_read_tokens + group.cache_write_tokens;
}

function measureOf(group: UsageGroup, measure: Measure): number {
  if (measure === "cost") return Number(group.cost_usd);
  if (measure === "calls") return group.calls;
  return allTokens(group);
}

function formatMeasure(value: number, measure: Measure): string {
  if (measure === "cost") return usd(value);
  if (measure === "tokens") return tokens(value);
  return String(value);
}

function unusable(totals: Totals): number {
  return totals.calls ? (totals.failed + totals.not_sent) / totals.calls : 0;
}

/** One headline figure, with how it compares with the days before. */
function Stat({ label, value, note }: { label: string; value: ReactNode; note: ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5 rounded-xl border bg-card p-4 shadow-xs">
      <span className="text-xs font-medium text-muted-foreground">{label}</span>
      <span className="font-heading text-2xl font-semibold tracking-tight">{value}</span>
      <span className="text-xs leading-relaxed text-muted-foreground">{note}</span>
    </div>
  );
}

function Legend() {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground" aria-label="Legend">
      {ORIGINS.map((origin) => (
        <li key={origin.key} className="flex items-center gap-1.5">
          <Swatch color={origin.color} />
          {origin.label}
        </li>
      ))}
    </ul>
  );
}

function originBars(rows: { key: string; automatic: number; asked: number }[], format: (n: number) => string): Bar[] {
  return rows.map((row) => {
    const parts = ORIGINS.map((origin) => ({ ...origin, value: row[origin.key] }));
    return {
      day: row.key,
      parts,
      total: row.automatic + row.asked,
      text: parts.map((part) => `${format(part.value)} ${part.label.toLowerCase()}`).join(", "),
    };
  });
}

/** A table of the same numbers as a chart: its colours are below 3:1 on the light surface. */
function TableToggle({ label, children }: { label: string; children: ReactNode }) {
  return (
    <details className="group text-sm">
      <summary className="inline-flex w-fit list-none items-center gap-1.5 rounded-md font-medium text-muted-foreground transition-colors outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 [&::-webkit-details-marker]:hidden">
        <ChevronRightIcon className="size-4 group-open:rotate-90" aria-hidden="true" />
        {label}
      </summary>
      <div className="mt-3 overflow-x-auto rounded-lg border">
        <table className="w-full text-left text-xs tabular-nums">{children}</table>
      </div>
    </details>
  );
}

const TH = "px-3 py-2 font-medium";
const TD = "px-3 py-1.5";

function Days({ data }: { data: AiDashboard }) {
  const cost = originBars(
    data.daily.map((day) => ({
      key: day.day,
      automatic: Number(day.automatic_cost_usd),
      asked: Number(day.asked_cost_usd),
    })),
    usd,
  );
  const calls = originBars(
    data.daily.map((day) => ({ key: day.day, automatic: day.automatic_calls, asked: day.asked_calls })),
    whole,
  );
  const asked = data.daily.reduce((sum, day) => sum + Number(day.asked_cost_usd), 0);
  const total = Number(data.totals.cost_usd);
  return (
    <Section
      title="Day by day"
      description={`What runs on a schedule and what you ask for, in your own time zone. ${
        total > 0 ? `${percent(asked / total)} of the cost was work you asked for.` : ""
      }`}
      contentClassName="flex flex-col gap-4"
    >
      <Legend />
      <div className="grid gap-6 lg:grid-cols-2">
        <BarChart title="Cost a day" bars={cost} format={dollars} />
        <BarChart title="Calls that reached the model, a day" bars={calls} format={whole} />
      </div>
      <TableToggle label="Show the days as a table">
        <thead className="bg-muted/50 text-muted-foreground">
          <tr>
            <th className={TH}>Day</th>
            <th className={`${TH} text-right`}>Calls on a schedule</th>
            <th className={`${TH} text-right`}>Calls you asked for</th>
            <th className={`${TH} text-right`}>Cost on a schedule</th>
            <th className={`${TH} text-right`}>Cost you asked for</th>
          </tr>
        </thead>
        <tbody>
          {data.daily.map((day) => (
            <tr key={day.day} className="border-t">
              <td className={`${TD} whitespace-nowrap`}>{shortDay(day.day)}</td>
              <td className={`${TD} text-right`}>{day.automatic_calls}</td>
              <td className={`${TD} text-right`}>{day.asked_calls}</td>
              <td className={`${TD} text-right whitespace-nowrap`}>{usd(day.automatic_cost_usd)}</td>
              <td className={`${TD} text-right whitespace-nowrap`}>{usd(day.asked_cost_usd)}</td>
            </tr>
          ))}
        </tbody>
      </TableToggle>
    </Section>
  );
}

function Hours({ data }: { data: AiDashboard }) {
  const bars = originBars(
    data.hours.map((hour) => ({ key: String(hour.hour), automatic: hour.automatic, asked: hour.asked })),
    whole,
  );
  const busiest = [...data.hours].sort((a, b) => b.automatic + b.asked - (a.automatic + a.asked))[0];
  const summary =
    busiest && busiest.automatic + busiest.asked > 0
      ? `The busiest hour is ${busiest.hour}:00, with ${busiest.automatic + busiest.asked} calls.`
      : "No calls reached the model.";
  return (
    <Section
      title="When calls are made"
      description={`Calls that reached the model, by the hour they were made, over the ${data.days} days. ${summary}`}
      contentClassName="flex flex-col gap-4"
    >
      <Legend />
      <BarChart title="Calls by hour of the day" bars={bars} format={whole} labelOf={hourLabel} />
      <TableToggle label="Show the hours as a table">
        <thead className="bg-muted/50 text-muted-foreground">
          <tr>
            <th className={TH}>Hour</th>
            <th className={`${TH} text-right`}>On a schedule</th>
            <th className={`${TH} text-right`}>When you ask</th>
          </tr>
        </thead>
        <tbody>
          {data.hours.map((hour) => (
            <tr key={hour.hour} className="border-t">
              <td className={TD}>{hour.hour}:00</td>
              <td className={`${TD} text-right`}>{hour.automatic}</td>
              <td className={`${TD} text-right`}>{hour.asked}</td>
            </tr>
          ))}
        </tbody>
      </TableToggle>
    </Section>
  );
}

/** Ranked rows: a name, a bar and a figure each, the bars on one baseline, in one hue. */
function Ranking({ rows }: { rows: { key: string; label: string; value: number; text: string; share: number }[] }) {
  const top = Math.max(0, ...rows.map((row) => row.value));
  return (
    <ul className="flex flex-col gap-3">
      {rows.map((row) => (
        <li
          key={row.key}
          className="grid grid-cols-[1fr_auto] items-center gap-x-4 gap-y-1.5 text-sm sm:grid-cols-[minmax(0,16rem)_minmax(5rem,1fr)_8.5rem]"
        >
          <span className="min-w-0 break-words">{row.label}</span>
          <span className="col-span-2 row-start-2 h-2 overflow-hidden rounded-sm bg-muted sm:col-span-1 sm:row-start-1 sm:col-start-2">
            <span
              className="block h-full rounded-r-sm bg-primary"
              style={{ width: `${top > 0 ? (row.value / top) * 100 : 0}%` }}
            />
          </span>
          <span className="text-right tabular-nums sm:col-start-3">
            <span className="font-medium">{row.text}</span>{" "}
            <span className="text-xs text-muted-foreground">{percent(row.share)}</span>
          </span>
        </li>
      ))}
    </ul>
  );
}

function Breakdown({ data }: { data: AiDashboard }) {
  const [grouping, setGrouping] = useState<Grouping>("task");
  const [measure, setMeasure] = useState<Measure>("cost");
  const groups = data.groups[grouping];
  const sum = groups.reduce((total, group) => total + measureOf(group, measure), 0);
  const rows = groups
    .map((group) => {
      const value = measureOf(group, measure);
      return { key: group.key, label: group.label, value, text: formatMeasure(value, measure), share: sum ? value / sum : 0 };
    })
    .filter((row) => row.value > 0)
    .sort((a, b) => b.value - a.value);
  return (
    <Section
      title="Where it went"
      description="The same calls grouped four ways. A kind of work counts every task it took: judging a posting for an application, say, with reading it."
      contentClassName="flex flex-col gap-4"
    >
      <div className="flex flex-wrap items-center gap-2">
        <SegmentedTabs label="Group the calls" value={grouping} options={GROUPINGS} onChange={setGrouping} />
        <SegmentedTabs label="Measure" value={measure} options={MEASURES} onChange={setMeasure} />
      </div>
      {rows.length ? (
        <Ranking rows={rows} />
      ) : (
        <p className="text-sm text-muted-foreground">Nothing to measure in these days.</p>
      )}
      <TableToggle label="Show every figure as a table">
        <thead className="bg-muted/50 text-muted-foreground">
          <tr>
            <th className={TH}>{GROUPINGS.find((option) => option.value === grouping)?.label.replace("By ", "")}</th>
            <th className={`${TH} text-right`}>Calls</th>
            <th className={`${TH} text-right`}>Answered</th>
            <th className={`${TH} text-right`}>Failed</th>
            <th className={`${TH} text-right`}>Not sent</th>
            <th className={`${TH} text-right`}>Tokens in</th>
            <th className={`${TH} text-right`}>Tokens out</th>
            <th className={`${TH} text-right`}>From the cache</th>
            <th className={`${TH} text-right`}>Cost</th>
            <th className={`${TH} text-right`}>Per answer</th>
          </tr>
        </thead>
        <tbody>
          {groups.map((group) => {
            const prompt = group.input_tokens + group.cache_read_tokens + group.cache_write_tokens;
            return (
              <tr key={group.key} className="border-t">
                <td className={`${TD} min-w-48`}>{group.label}</td>
                <td className={`${TD} text-right`}>{group.calls}</td>
                <td className={`${TD} text-right`}>{group.answered}</td>
                <td className={`${TD} text-right`}>{group.failed}</td>
                <td className={`${TD} text-right`}>{group.not_sent}</td>
                <td className={`${TD} text-right`}>{tokens(group.input_tokens + group.cache_read_tokens + group.cache_write_tokens)}</td>
                <td className={`${TD} text-right`}>{tokens(group.output_tokens)}</td>
                <td className={`${TD} text-right`}>{percent(prompt ? group.cache_read_tokens / prompt : null)}</td>
                <td className={`${TD} text-right whitespace-nowrap`}>{usd(group.cost_usd)}</td>
                <td className={`${TD} text-right whitespace-nowrap`}>
                  {group.answered ? usd(Number(group.cost_usd) / group.answered) : "—"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </TableToggle>
    </Section>
  );
}

function Endings({ data }: { data: AiDashboard }) {
  const totals = data.totals;
  const rows = [
    { key: "answered", label: "Answered", value: totals.answered },
    { key: "failed", label: "Reached the model, not usable", value: totals.failed },
    { key: "not_sent", label: "Not sent", value: totals.not_sent },
  ].map((row) => ({ ...row, text: String(row.value), share: totals.calls ? row.value / totals.calls : 0 }));
  const reasons = Object.entries(totals.errors).slice(0, 6);
  return (
    <Section
      title="How calls ended"
      description="A call not sent was held back by a limit or a pause, or found no gateway: what it was for waits."
      contentClassName="flex flex-col gap-5"
    >
      <Ranking rows={rows} />
      {reasons.length > 0 && (
        <div className="flex flex-col gap-2">
          <h3 className="text-xs font-medium text-muted-foreground">The most common reasons</h3>
          <ul className="flex flex-col gap-1.5 text-sm">
            {reasons.map(([reason, count]) => (
              <li key={reason} className="flex items-baseline justify-between gap-4">
                <span className="min-w-0 break-words">{reasonLabel(reason)}</span>
                <span className="tabular-nums">{count}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Section>
  );
}

function Stats({ data }: { data: AiDashboard }) {
  const { totals, previous, days, month } = data;
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
      <Stat label="Cost" value={usd(totals.cost_usd)} note={compared(Number(totals.cost_usd), Number(previous.cost_usd), days)} />
      <Stat
        label="Calls that reached the model"
        value={totals.billed}
        note={compared(totals.billed, previous.billed, days)}
      />
      <Stat
        label="Cost per usable answer"
        value={usd(totals.cost_per_answer)}
        note={
          totals.cost_per_answer && previous.cost_per_answer
            ? compared(Number(totals.cost_per_answer), Number(previous.cost_per_answer), days)
            : "Failures included in the cost"
        }
      />
      <Stat
        label="Failed or not sent"
        value={percent(totals.calls ? unusable(totals) : null)}
        note={`${totals.failed} failed, ${totals.not_sent} not sent; ${compared(unusable(totals), unusable(previous), days, true)}`}
      />
      <Stat
        label="Prompt read from the cache"
        value={percent(totals.cache_hit_rate)}
        note={
          totals.cache_hit_rate !== null && previous.cache_hit_rate !== null
            ? compared(totals.cache_hit_rate, previous.cache_hit_rate, days, true)
            : "Of all the prompt sent; a cached prompt is billed at a lower price"
        }
      />
      <Stat
        label="This month so far"
        value={usd(month.cost_usd)}
        note={
          month.projected_usd !== null
            ? `Day ${month.day} of ${month.days_in_month}: at this pace, ${usd(month.projected_usd)} by the end of the month`
            : `Day ${month.day} of ${month.days_in_month}`
        }
      />
    </div>
  );
}

/** The person's model calls over a period, at a glance and grouped, with the period before. */
export function Dashboard() {
  const [period, setPeriod] = useState<Period>("30");
  const dashboard = useAiDashboard(Number(period));
  const data = dashboard.data;

  return (
    <section className="flex flex-col gap-4" aria-labelledby="dashboard-title">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="dashboard-title" className="font-heading text-base font-semibold">
          {data ? `${shortDay(data.first_day)} to ${shortDay(data.last_day)}` : "Your model calls over time"}
        </h2>
        <SegmentedTabs label="Period" value={period} options={PERIODS} onChange={setPeriod} />
      </div>
      {dashboard.isPending && <Loading />}
      {dashboard.isError && <ErrorAlert>{dashboard.error.message}</ErrorAlert>}
      {data && data.totals.calls === 0 && (
        <EmptyState icon={BarChart3Icon} title="No model calls in these days">
          Calls appear here once the feed is read and judged, or once you ask for a CV, a letter or an analysis.
        </EmptyState>
      )}
      {data && data.totals.calls > 0 && (
        <>
          <Stats data={data} />
          <Days data={data} />
          <div className="grid gap-6 lg:grid-cols-2">
            <Hours data={data} />
            <Endings data={data} />
          </div>
          <Breakdown data={data} />
        </>
      )}
    </section>
  );
}
