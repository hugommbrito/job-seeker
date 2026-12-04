import { BriefcaseBusinessIcon, ChevronDownIcon, SearchXIcon } from "lucide-react";
import { type CSSProperties, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router";

import { useApplications } from "@/api/applications";
import { ImportDialog } from "@/components/applications/ImportDialog";
import { NewApplicationDialog } from "@/components/applications/NewApplicationDialog";
import { StatusBadge } from "@/components/applications/StatusBadge";
import { useCanWrite } from "@/auth/user";
import { Page, PageHeader } from "@/components/layout/Page";
import { EmptyState, ErrorAlert, Loading } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import {
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { formatDay, formatInstant } from "@/lib/dates";
import {
  activeFilterCount,
  DEFAULT_FILTERS,
  type SortKey,
  type StatusFilter,
  useFilters,
} from "@/lib/filters";
import { STAGE_LABELS, STAGES } from "@/lib/stages";

const SORT_LABELS: Record<SortKey, string> = {
  updated: "Recently updated",
  company: "Company",
  applied: "Applied date",
  next_action: "Next action due",
};

const STATUS_LABELS: Record<StatusFilter, string> = {
  all: "All",
  open: "Open",
  closed: "Closed",
};

/**
 * A soft shadow at an edge with more columns past it, so a phone shows that the table scrolls.
 * The covers move with the content and hide each shadow once its edge is reached.
 */
const SCROLL_SHADOWS: CSSProperties = {
  background: [
    "linear-gradient(to right, var(--card) 30%, transparent) left center / 3rem 100% no-repeat local",
    "linear-gradient(to left, var(--card) 30%, transparent) right center / 3rem 100% no-repeat local",
    "radial-gradient(farthest-side at 0 50%, color-mix(in oklch, var(--foreground) 14%, transparent), transparent) left center / 0.875rem 100% no-repeat scroll",
    "radial-gradient(farthest-side at 100% 50%, color-mix(in oklch, var(--foreground) 14%, transparent), transparent) right center / 0.875rem 100% no-repeat scroll",
  ].join(", "),
};

/** The small label above each control in the filter bar. */
const FILTER_LABEL = "text-xs font-medium text-muted-foreground";

/** A search box that writes to the URL after the typing stops, not on every key. */
function SearchBox({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const [text, setText] = useState(value);
  // When the URL changes from elsewhere (back button, "Clear filters"), show what it says.
  const [shown, setShown] = useState(value);
  if (value !== shown) {
    setShown(value);
    setText(value);
  }
  useEffect(() => {
    if (text === value) return;
    const timer = setTimeout(() => onChange(text), 300);
    return () => clearTimeout(timer);
  }, [text, value, onChange]);
  return (
    <div className="col-span-2 flex flex-col gap-1.5">
      <Label htmlFor="filter-q" className={FILTER_LABEL}>
        Search
      </Label>
      <Input
        id="filter-q"
        type="search"
        placeholder="Company or role"
        className="w-full bg-card sm:w-64"
        value={text}
        onChange={(event) => setText(event.target.value)}
      />
    </div>
  );
}

export function ApplicationsPage() {
  const [filters, setFilters] = useFilters();
  const applications = useApplications(filters);
  const canWrite = useCanWrite();
  const navigate = useNavigate();
  const rows = applications.data ?? [];

  return (
    <Page>
      <PageHeader
        title="Applications"
        description="Every application in one table. Search, filter and sort it, and open a row to see the whole application."
        actions={
          canWrite && (
            <>
              <ImportDialog />
              <NewApplicationDialog />
            </>
          )
        }
      />

      {/* Two columns on a phone, one wrapping row from there up. */}
      <div className="grid grid-cols-2 gap-3 sm:flex sm:flex-wrap sm:items-end">
        <SearchBox value={filters.q} onChange={(q) => setFilters({ q })} />
        <div className="flex min-w-0 flex-col gap-1.5">
          <Label htmlFor="filter-status" className={FILTER_LABEL}>
            Status
          </Label>
          <NativeSelect
            id="filter-status"
            className="w-full bg-card sm:w-fit"
            value={filters.status}
            onChange={(event) => setFilters({ status: event.target.value as StatusFilter })}
          >
            {(Object.keys(STATUS_LABELS) as StatusFilter[]).map((status) => (
              <NativeSelectOption key={status} value={status}>
                {STATUS_LABELS[status]}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
        <div className="flex min-w-0 flex-col gap-1.5">
          <span className={FILTER_LABEL}>Stages</span>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                variant="outline"
                className="w-full justify-between bg-card font-normal sm:w-auto sm:max-w-72"
              >
                <span className="truncate">
                  {filters.stages.length === 0
                    ? "Any stage"
                    : filters.stages.map((stage) => STAGE_LABELS[stage]).join(", ")}
                </span>
                <ChevronDownIcon className="text-muted-foreground" aria-hidden="true" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" className="w-52">
              <DropdownMenuLabel>Show stages</DropdownMenuLabel>
              {STAGES.map((stage) => {
                const id = `filter-stage-${stage}`;
                const checked = filters.stages.includes(stage);
                return (
                  <div
                    key={stage}
                    className="flex items-center gap-2.5 rounded-md px-2 py-1.5 text-sm transition-colors hover:bg-muted"
                  >
                    <Checkbox
                      id={id}
                      checked={checked}
                      onCheckedChange={(next) =>
                        setFilters({
                          stages: next
                            ? STAGES.filter((s) => s === stage || filters.stages.includes(s))
                            : filters.stages.filter((s) => s !== stage),
                        })
                      }
                    />
                    <Label htmlFor={id} className="flex-1 font-normal">
                      {STAGE_LABELS[stage]}
                    </Label>
                  </div>
                );
              })}
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
        <div className="flex min-w-0 flex-col gap-1.5">
          <Label htmlFor="filter-sort" className={FILTER_LABEL}>
            Sort by
          </Label>
          <NativeSelect
            id="filter-sort"
            className="w-full bg-card sm:w-fit"
            value={filters.sort}
            onChange={(event) => setFilters({ sort: event.target.value as SortKey })}
          >
            {(Object.keys(SORT_LABELS) as SortKey[]).map((sort) => (
              <NativeSelectOption key={sort} value={sort}>
                {SORT_LABELS[sort]}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
        {activeFilterCount(filters) > 0 && (
          <Button
            variant="ghost"
            className="self-end text-muted-foreground"
            onClick={() => setFilters(DEFAULT_FILTERS)}
          >
            Clear filters
          </Button>
        )}
      </div>

      {applications.isPending && <Loading />}
      {applications.isError && <ErrorAlert>{applications.error.message}</ErrorAlert>}
      {applications.isSuccess && rows.length === 0 && (
        <EmptyState
          icon={activeFilterCount(filters) > 0 ? SearchXIcon : BriefcaseBusinessIcon}
          title={
            activeFilterCount(filters) > 0
              ? "No application matches these filters."
              : "No applications yet."
          }
        >
          {activeFilterCount(filters) > 0
            ? "Try another search, or clear the filters to see every application."
            : "The applications you add or import are listed here."}
        </EmptyState>
      )}
      {rows.length > 0 && (
        <div className="overflow-hidden rounded-xl border bg-card shadow-xs">
          {/* The generated Table's own scroll box cannot take the shadows, so this is that box. */}
          <div className="overflow-x-auto" style={SCROLL_SHADOWS}>
            <table data-slot="table" className="w-full caption-bottom text-sm">
              {/* A narrow role column on a phone, so the status starts in view; the rest scrolls. */}
              <TableHeader className="bg-muted/50 dark:bg-muted/30">
                <TableRow className="hover:bg-transparent">
                  <TableHead className="h-10 px-4 text-xs text-muted-foreground">Company</TableHead>
                  <TableHead className="h-10 px-4 text-xs text-muted-foreground">Role</TableHead>
                  <TableHead className="h-10 px-4 text-xs text-muted-foreground">Status</TableHead>
                  <TableHead className="h-10 px-4 text-xs text-muted-foreground">Applied</TableHead>
                  <TableHead className="h-10 px-4 text-xs text-muted-foreground">Next action</TableHead>
                  <TableHead className="h-10 px-4 text-xs text-muted-foreground">Updated</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((row) => (
                  <TableRow
                    key={row.id}
                    className="cursor-pointer hover:bg-accent/60 dark:hover:bg-accent/40"
                    onClick={() => void navigate(`/applications/${row.id}`)}
                  >
                    <TableCell className="px-4 py-3 font-medium">
                      <Link
                        to={`/applications/${row.id}`}
                        onClick={(e) => e.stopPropagation()}
                        className="rounded-sm underline-offset-4 outline-none hover:text-primary hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
                      >
                        {row.company_name}
                      </Link>
                    </TableCell>
                    <TableCell className="max-w-40 truncate px-4 py-3 sm:max-w-64" title={row.role_title}>
                      {row.role_title}
                    </TableCell>
                    <TableCell className="px-4 py-3">
                      {/* One line, so a closed row is as tall as the rest when the table scrolls. */}
                      <span className="inline-flex w-max align-middle">
                        <StatusBadge stage={row.stage} outcome={row.outcome} />
                      </span>
                    </TableCell>
                    <TableCell className="px-4 py-3 tabular-nums">{formatDay(row.applied_at)}</TableCell>
                    <TableCell className="max-w-56 truncate px-4 py-3">
                      {row.next_action}
                      {row.next_action_due && (
                        <span className="text-muted-foreground tabular-nums">
                          {" "}
                          · {formatDay(row.next_action_due)}
                        </span>
                      )}
                    </TableCell>
                    <TableCell className="px-4 py-3 text-muted-foreground tabular-nums">
                      {formatInstant(row.updated_at)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </table>
          </div>
        </div>
      )}
    </Page>
  );
}
