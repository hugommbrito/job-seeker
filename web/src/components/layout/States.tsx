import {
  CircleAlertIcon,
  CircleCheckIcon,
  InfoIcon,
  LoaderCircleIcon,
  type LucideIcon,
  TriangleAlertIcon,
} from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/** Something is on its way. The words stay, so the wait reads the same to a screen reader. */
export function Loading({ children = "Loading…", className }: { children?: ReactNode; className?: string }) {
  return (
    <p className={cn("flex items-center gap-2 text-sm text-muted-foreground", className)}>
      <LoaderCircleIcon className="size-4 animate-spin" aria-hidden="true" />
      {children}
    </p>
  );
}

/** A whole page waiting on its data. */
export function PageLoading() {
  return (
    <div className="flex flex-1 items-center justify-center px-4 py-24">
      <Loading />
    </div>
  );
}

/** A failure the person should see: the server's own words, in a box that stands out. */
export function ErrorAlert({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <p
      role="alert"
      className={cn(
        "flex items-start gap-2 rounded-lg border border-destructive/25 bg-destructive/5 px-3 py-2.5 text-sm text-destructive",
        className,
      )}
    >
      <CircleAlertIcon className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <span className="min-w-0 break-words">{children}</span>
    </p>
  );
}

/** A failure that belongs to the form or control right above it. */
export function FormError({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <p role="alert" className={cn("text-sm text-destructive", className)}>
      {children}
    </p>
  );
}

/** Nothing to show yet, said plainly, with what to do about it when there is something. */
export function EmptyState({
  icon: Icon,
  title,
  children,
  action,
  level = 2,
  className,
}: {
  icon?: LucideIcon;
  title: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
  /** 1 when the empty state is the whole page and its title is the page's heading. */
  level?: 1 | 2;
  className?: string;
}) {
  const Heading = level === 1 ? "h1" : "h2";
  return (
    <div
      className={cn(
        "flex flex-col items-center gap-3 rounded-xl border border-dashed bg-card/50 px-6 py-14 text-center",
        className,
      )}
    >
      {Icon && (
        <span className="flex size-11 items-center justify-center rounded-full bg-accent text-accent-foreground">
          <Icon className="size-5" aria-hidden="true" />
        </span>
      )}
      <Heading className="font-heading text-base font-semibold">{title}</Heading>
      {children && <div className="max-w-sm text-sm text-muted-foreground">{children}</div>}
      {action}
    </div>
  );
}

const CALLOUT_TONES = {
  neutral: { box: "bg-muted/40 text-muted-foreground dark:bg-muted/25", icon: "", default: InfoIcon },
  info: { box: "border-info/25 bg-info/5 dark:bg-info/10", icon: "text-info", default: InfoIcon },
  success: {
    box: "border-success/25 bg-success/5 dark:bg-success/10",
    icon: "text-success",
    default: CircleCheckIcon,
  },
  warning: {
    box: "border-warning/30 bg-warning/5 dark:bg-warning/10",
    icon: "text-warning",
    default: TriangleAlertIcon,
  },
  danger: {
    box: "border-destructive/25 bg-destructive/5 dark:bg-destructive/10",
    icon: "text-destructive",
    default: CircleAlertIcon,
  },
} as const;

/**
 * Where something stands, in a tinted box: the words say it, the tint and icon only help.
 * `busy` swaps the icon for a spinner while work is under way; `actions` sit at the end, or
 * under the text on a phone. A failure the page must announce is an `ErrorAlert` instead.
 */
export function Callout({
  tone = "neutral",
  icon,
  busy = false,
  role,
  actions,
  className,
  children,
}: {
  tone?: keyof typeof CALLOUT_TONES;
  icon?: LucideIcon;
  busy?: boolean;
  role?: "status";
  actions?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  const style = CALLOUT_TONES[tone];
  const Icon = busy ? LoaderCircleIcon : (icon ?? style.default);
  return (
    <div
      role={role}
      className={cn(
        "flex flex-col gap-3 rounded-xl border px-4 py-3 text-sm sm:flex-row sm:items-center",
        style.box,
        className,
      )}
    >
      <div className="flex min-w-0 flex-1 items-start gap-2.5">
        <Icon className={cn("mt-0.5 size-4 shrink-0", style.icon, busy && "animate-spin")} aria-hidden="true" />
        <div className="min-w-0 space-y-2 leading-relaxed">{children}</div>
      </div>
      {actions && (
        <div className="flex flex-wrap items-center gap-2 pl-6.5 sm:shrink-0 sm:pl-0">{actions}</div>
      )}
    </div>
  );
}
