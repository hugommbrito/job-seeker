import { ArrowLeftIcon } from "lucide-react";
import { type ReactNode, useEffect } from "react";
import { Link } from "react-router";

import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";

/** How wide a page's content may grow. Reading and forms stay narrow; lists and tables get room;
 * the board takes the whole screen because its columns scroll sideways. */
const WIDTHS = {
  narrow: "max-w-3xl",
  default: "max-w-6xl",
  wide: "max-w-none",
} as const;

export type PageWidth = keyof typeof WIDTHS;

/** The frame of every page in the shell: the same gutters and vertical rhythm everywhere. */
export function Page({
  width = "default",
  className,
  children,
}: {
  width?: PageWidth;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-1 flex-col px-4 py-6 sm:px-6 lg:px-10 lg:py-8">
      <div className={cn("mx-auto flex w-full flex-col gap-6", WIDTHS[width], className)}>
        {children}
      </div>
    </div>
  );
}

/** A quiet link back to the page this one belongs to. */
export function BackLink({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link
      to={to}
      className="inline-flex w-fit items-center gap-1.5 rounded-md text-sm text-muted-foreground transition-colors hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
    >
      <ArrowLeftIcon className="size-4" aria-hidden="true" />
      {children}
    </Link>
  );
}

const APP_NAME = "job-seeker";

/** Name the browser tab after the page, so tabs and history entries can be told apart. */
function useDocumentTitle(title: ReactNode) {
  const text = typeof title === "string" ? title : null;
  useEffect(() => {
    if (!text) return;
    document.title = `${text} · ${APP_NAME}`;
    return () => {
      document.title = APP_NAME;
    };
  }, [text]);
}

/**
 * The page's title, what it is for, and its main actions. The title is the page's only `h1`,
 * and names the browser tab when it is plain text.
 * `description` may hold links; pass a string or inline content, or paragraphs for more.
 */
export function PageHeader({
  title,
  description,
  actions,
  back,
  meta,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  back?: { to: string; label: string };
  /** Small facts under the title, such as a status badge. */
  meta?: ReactNode;
}) {
  useDocumentTitle(title);
  return (
    <header className="flex flex-col gap-3">
      {back && <BackLink to={back.to}>{back.label}</BackLink>}
      <div className="flex flex-col gap-1.5">
        {/* Actions share the title's row, so the description below keeps the full width; on
            a phone they wrap under a long title instead of squeezing it. */}
        <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
          <h1 className="min-w-0 font-heading text-2xl font-semibold tracking-tight break-words">
            {title}
          </h1>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </div>
        {description && (
          // Block flow, not flex: text and a link passed side by side must stay on one line.
          <div className="max-w-prose space-y-2 text-sm leading-relaxed text-muted-foreground">
            {description}
          </div>
        )}
        {meta && <div className="flex flex-wrap items-center gap-2 pt-0.5">{meta}</div>}
      </div>
    </header>
  );
}

/**
 * A titled card: the unit a detail or settings page is built from. The title is an `h2`, so a
 * screen reader can move between sections.
 */
export function Section({
  title,
  description,
  actions,
  className,
  contentClassName,
  children,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  className?: string;
  contentClassName?: string;
  children: ReactNode;
}) {
  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle>
          <h2 className="font-heading text-base font-semibold tracking-tight">{title}</h2>
        </CardTitle>
        {description && <CardDescription>{description}</CardDescription>}
        {actions && <CardAction>{actions}</CardAction>}
      </CardHeader>
      <CardContent className={contentClassName}>{children}</CardContent>
    </Card>
  );
}
