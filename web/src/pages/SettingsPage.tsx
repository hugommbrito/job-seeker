import { LockIcon } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";

import { type Profile, useProfile } from "@/api/profile";
import { useCanWrite } from "@/auth/user";
import { Page, PageHeader, Section } from "@/components/layout/Page";
import { EmptyState, ErrorAlert, PageLoading } from "@/components/layout/States";
import {
  FiltersSection,
  HomeSection,
  NotificationsSection,
  TimezoneSection,
  TracksSection,
} from "@/components/settings/Sections";
import { AnswersSection } from "@/components/settings/AnswersSection";
import { CvDetailsSection } from "@/components/settings/CvDetailsSection";
import { EmailSection } from "@/components/settings/EmailSection";
import { FactsSection } from "@/components/settings/FactsSection";
import { MailboxSection } from "@/components/settings/MailboxSection";
import { PushSection } from "@/components/settings/PushSection";
import { RankingSection } from "@/components/settings/RankingSection";
import { SearchesSection } from "@/components/settings/SearchesSection";
import { TelegramSection } from "@/components/settings/TelegramSection";
import { cn } from "@/lib/utils";

interface Entry {
  id: string;
  title: string;
  render: (profile: Profile) => ReactNode;
}

interface Group {
  label: string;
  entries: Entry[];
}

/**
 * Fourteen sections in four groups, so a long page reads as a few short ones: what the search
 * looks for, how the app reaches you, the mailbox it reads, and where you are.
 */
const GROUPS: Group[] = [
  {
    label: "Your search",
    entries: [
      { id: "tracks", title: "Tracks", render: () => <TracksSection /> },
      { id: "cv-details", title: "CV details", render: () => <CvDetailsSection /> },
      { id: "screening-answers", title: "Screening answers", render: () => <AnswersSection /> },
      { id: "application-facts", title: "Application facts", render: () => <FactsSection /> },
      { id: "saved-searches", title: "Saved searches", render: () => <SearchesSection /> },
      { id: "filters", title: "Filters", render: (profile) => <FiltersSection profile={profile} /> },
      { id: "ranking", title: "Ranking", render: (profile) => <RankingSection profile={profile} /> },
    ],
  },
  {
    label: "Staying in touch",
    entries: [
      {
        id: "notifications",
        title: "Notifications",
        render: (profile) => <NotificationsSection profile={profile} />,
      },
      { id: "telegram", title: "Telegram", render: () => <TelegramSection /> },
      { id: "email", title: "Email", render: () => <EmailSection /> },
      { id: "this-browser", title: "This browser", render: () => <PushSection /> },
    ],
  },
  {
    label: "Your mailbox",
    entries: [{ id: "email-reading", title: "Email reading", render: () => <MailboxSection /> }],
  },
  {
    label: "Place and time",
    entries: [
      { id: "home", title: "Home", render: (profile) => <HomeSection profile={profile} /> },
      { id: "timezone", title: "Timezone", render: (profile) => <TimezoneSection profile={profile} /> },
    ],
  },
];

const anchor = (id: string) => `settings-${id}`;

/**
 * The section nearest the top of the screen, so the contents can show where the reader is. A
 * section picked from the contents stays marked until the reader scrolls again: the last ones
 * are too short to ever reach the top of the screen.
 */
function useCurrentSection(ids: string[], ready: boolean): [string | undefined, (id: string) => void] {
  const [current, setCurrent] = useState<string>();
  const pinned = useRef(false);
  const pin = useCallback((id: string) => {
    pinned.current = true;
    setCurrent(id);
  }, []);
  useEffect(() => {
    // Old browsers and the test DOM have no observer; the contents then simply stay unmarked.
    if (!ready || typeof IntersectionObserver === "undefined") return;
    const visible = new Set<string>();
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) visible.add(entry.target.id);
          else visible.delete(entry.target.id);
        }
        if (pinned.current) return;
        const first = ids.find((id) => visible.has(anchor(id)));
        if (first) setCurrent(first);
      },
      // A band across the upper part of the screen: a section counts once its top reaches it.
      { rootMargin: "-10% 0px -60% 0px" },
    );
    for (const id of ids) {
      const element = document.getElementById(anchor(id));
      if (element) observer.observe(element);
    }
    const release = () => {
      pinned.current = false;
    };
    const events = ["wheel", "touchmove", "keydown"] as const;
    for (const name of events) window.addEventListener(name, release, { passive: true });
    return () => {
      observer.disconnect();
      for (const name of events) window.removeEventListener(name, release);
    };
  }, [ids, ready]);
  return [current, pin];
}

const IDS = GROUPS.flatMap((group) => group.entries.map((entry) => entry.id));

function Contents({ current, onPick }: { current: string | undefined; onPick: (id: string) => void }) {
  return (
    <nav
      aria-label="On this page"
      className="sticky top-8 hidden max-h-[calc(100svh-4rem)] self-start overflow-y-auto lg:block"
    >
      <div className="flex flex-col gap-5">
        {GROUPS.map((group) => (
          <div key={group.label} className="flex flex-col gap-1">
            <span className="px-2.5 pb-1 text-xs font-medium text-muted-foreground">
              {group.label}
            </span>
            <ul className="flex flex-col gap-0.5">
              {group.entries.map((entry) => (
                <li key={entry.id}>
                  <a
                    href={`#${anchor(entry.id)}`}
                    aria-current={current === entry.id ? "location" : undefined}
                    onClick={() => onPick(entry.id)}
                    className={cn(
                      "flex h-8 items-center rounded-lg px-2.5 text-sm text-muted-foreground transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none",
                      current === entry.id &&
                        "bg-accent font-medium text-accent-foreground hover:bg-accent hover:text-accent-foreground",
                    )}
                  >
                    {entry.title}
                  </a>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </nav>
  );
}

export function SettingsPage() {
  const profile = useProfile();
  const canWrite = useCanWrite();
  const [current, pin] = useCurrentSection(IDS, profile.isSuccess && canWrite);

  if (profile.isPending) return <PageLoading />;
  if (profile.isError) {
    return (
      <Page width="narrow">
        <ErrorAlert>{profile.error.message}</ErrorAlert>
      </Page>
    );
  }
  if (!canWrite) {
    return (
      <Page width="narrow">
        <PageHeader title="Settings" />
        <EmptyState icon={LockIcon} title="Settings are not part of the demo" />
      </Page>
    );
  }
  return (
    <Page className="max-w-5xl">
      <PageHeader title="Settings" />
      <div className="grid gap-10 lg:grid-cols-[12rem_minmax(0,1fr)] xl:grid-cols-[13rem_minmax(0,1fr)]">
        <Contents current={current} onPick={pin} />
        <div className="flex min-w-0 flex-col gap-10">
          {GROUPS.map((group) => {
            const labelId = `settings-group-${group.label.toLowerCase().replace(/\s+/g, "-")}`;
            return (
              <section key={group.label} aria-labelledby={labelId} className="flex flex-col gap-4">
                <p
                  id={labelId}
                  className="text-xs font-medium text-muted-foreground"
                >
                  {group.label}
                </p>
                {group.entries.map((entry) => (
                  // Clear of the phone's top bar, and of the screen's edge on a desktop.
                  <div key={entry.id} id={anchor(entry.id)} className="scroll-mt-20 lg:scroll-mt-8">
                    <Section title={entry.title}>{entry.render(profile.data)}</Section>
                  </div>
                ))}
              </section>
            );
          })}
        </div>
      </div>
    </Page>
  );
}
