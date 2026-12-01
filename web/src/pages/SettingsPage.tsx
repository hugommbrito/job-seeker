import type { ReactNode } from "react";

import { useProfile } from "@/api/profile";
import { useCanWrite } from "@/auth/user";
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
import { MailboxSection } from "@/components/settings/MailboxSection";
import { PushSection } from "@/components/settings/PushSection";
import { RankingSection } from "@/components/settings/RankingSection";
import { SearchesSection } from "@/components/settings/SearchesSection";
import { TelegramSection } from "@/components/settings/TelegramSection";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
      </CardHeader>
      <CardContent>{children}</CardContent>
    </Card>
  );
}

export function SettingsPage() {
  const profile = useProfile();
  const canWrite = useCanWrite();

  if (profile.isPending) return <p className="p-4 text-sm text-muted-foreground">Loading…</p>;
  if (profile.isError) {
    return (
      <p role="alert" className="p-4 text-sm">
        {profile.error.message}
      </p>
    );
  }
  if (!canWrite) {
    return <p className="p-4 text-sm text-muted-foreground">Settings are not part of the demo.</p>;
  }
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4 p-4">
      <h1 className="font-heading text-lg font-semibold">Settings</h1>
      <Section title="Tracks">
        <TracksSection />
      </Section>
      <Section title="CV details">
        <CvDetailsSection />
      </Section>
      <Section title="Screening answers">
        <AnswersSection />
      </Section>
      <Section title="Saved searches">
        <SearchesSection />
      </Section>
      <Section title="Filters">
        <FiltersSection profile={profile.data} />
      </Section>
      <Section title="Ranking">
        <RankingSection profile={profile.data} />
      </Section>
      <Section title="Notifications">
        <NotificationsSection profile={profile.data} />
      </Section>
      <Section title="Telegram">
        <TelegramSection />
      </Section>
      <Section title="Email">
        <EmailSection />
      </Section>
      <Section title="This browser">
        <PushSection />
      </Section>
      <Section title="Email reading">
        <MailboxSection />
      </Section>
      <Section title="Home">
        <HomeSection profile={profile.data} />
      </Section>
      <Section title="Timezone">
        <TimezoneSection profile={profile.data} />
      </Section>
    </div>
  );
}
