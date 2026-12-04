import { ArrowRightIcon, BellIcon, CheckCheckIcon } from "lucide-react";
import { Link } from "react-router";

import { useMarkRead, useNotifications } from "@/api/notifications";
import { useCanWrite } from "@/auth/user";
import { Page, PageHeader } from "@/components/layout/Page";
import { EmptyState, ErrorAlert, Loading } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import { formatInstant } from "@/lib/dates";
import { cn } from "@/lib/utils";

/** Only app paths become links: a notification never sends anyone off the site. */
function isAppPath(link: string): boolean {
  return link.startsWith("/") && !link.startsWith("//");
}

export function NotificationsPage() {
  const notifications = useNotifications();
  const markRead = useMarkRead();
  const canWrite = useCanWrite();
  const items = notifications.data?.items ?? [];

  return (
    <Page width="narrow">
      <PageHeader
        title="Notifications"
        actions={
          canWrite &&
          (notifications.data?.unread ?? 0) > 0 && (
            <Button variant="outline" onClick={() => markRead.mutate(undefined)}>
              <CheckCheckIcon aria-hidden="true" />
              Mark all as read
            </Button>
          )
        }
      />
      {notifications.isPending && <Loading />}
      {notifications.isError && <ErrorAlert>{notifications.error.message}</ErrorAlert>}
      {notifications.isSuccess && items.length === 0 && <EmptyState icon={BellIcon} title="Nothing yet." />}
      {items.length > 0 && (
        <ul className="flex flex-col gap-2">
          {items.map((item) => (
            <li
              key={item.id}
              className={cn(
                "flex gap-3 rounded-xl border bg-card p-4 text-sm shadow-xs",
                !item.read && "border-primary/30 bg-accent/40 dark:bg-accent/25",
              )}
            >
              {/* Unread is a dot and a heavier title, not a colour alone. */}
              <span
                aria-hidden="true"
                className={cn("mt-1.5 size-2 shrink-0 rounded-full", item.read ? "bg-transparent" : "bg-primary")}
              />
              <div className="flex min-w-0 flex-1 flex-col gap-1.5">
                <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5">
                  <span className={cn("min-w-0 break-words", item.read ? "font-medium" : "font-semibold")}>
                    {item.title}
                  </span>
                  <time dateTime={item.created_at} className="shrink-0 text-xs text-muted-foreground tabular-nums">
                    {formatInstant(item.created_at)}
                  </time>
                </div>
                {item.body && (
                  <p className="leading-relaxed break-words whitespace-pre-wrap text-muted-foreground">{item.body}</p>
                )}
                {item.link && isAppPath(item.link) && (
                  <Link
                    to={item.link}
                    className="link mt-0.5 inline-flex w-fit items-center gap-1"
                    onClick={() => canWrite && !item.read && markRead.mutate([item.id])}
                  >
                    Open
                    <ArrowRightIcon className="size-3.5" aria-hidden="true" />
                  </Link>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
    </Page>
  );
}
