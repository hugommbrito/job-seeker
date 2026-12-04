import {
  ArrowLeftIcon,
  BellIcon,
  FilterIcon,
  GlobeIcon,
  HouseIcon,
  type LucideIcon,
  TargetIcon,
} from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";

import { type Profile, useProfile, useUpdateProfile } from "@/api/profile";
import { Page } from "@/components/layout/Page";
import { ErrorAlert, PageLoading } from "@/components/layout/States";
import {
  FiltersSection,
  HomeSection,
  NotificationsSection,
  TimezoneSection,
  TracksSection,
} from "@/components/settings/Sections";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader } from "@/components/ui/card";
import { cn } from "@/lib/utils";

interface Step {
  title: string;
  description: string;
  icon: LucideIcon;
  render: (profile: Profile, next: () => void) => React.ReactNode;
}

const NEXT = "Save and continue";

// Keyed on the step, so each form starts from the profile as it is now.
const STEPS: Step[] = [
  {
    title: "Where you are",
    description: "Reminders and quiet hours follow your own clock.",
    icon: GlobeIcon,
    render: (profile, next) => <TimezoneSection profile={profile} submitLabel={NEXT} onSaved={next} />,
  },
  {
    title: "What you are looking for",
    description: "Add one track per kind of role. You can add more later.",
    icon: TargetIcon,
    render: (_profile, next) => <TracksSection submitLabel="Continue" onSaved={next} />,
  },
  {
    title: "What rules a posting out",
    description: "All optional. Nothing is ruled out on a fact the posting does not state.",
    icon: FilterIcon,
    render: (profile, next) => <FiltersSection profile={profile} submitLabel={NEXT} onSaved={next} />,
  },
  {
    title: "Where you would commute from",
    description: "Optional, and it never leaves this server.",
    icon: HouseIcon,
    render: (profile, next) => <HomeSection profile={profile} submitLabel={NEXT} onSaved={next} />,
  },
  {
    title: "How you hear from the app",
    description: "Reminders appear in the app. A phone channel can be linked in Settings.",
    icon: BellIcon,
    render: (profile, next) => <NotificationsSection profile={profile} submitLabel={NEXT} onSaved={next} />,
  },
];

/** How far along the setup is. The sentence above it says the same in words. */
function Progress({ index }: { index: number }) {
  return (
    <div className="flex gap-1.5" aria-hidden="true">
      {STEPS.map((step, at) => (
        <span
          key={step.title}
          className={cn(
            "h-1.5 flex-1 rounded-full transition-colors",
            at <= index ? "bg-primary" : "bg-muted-foreground/20",
          )}
        />
      ))}
    </div>
  );
}

export function WelcomePage() {
  const profile = useProfile();
  const finish = useUpdateProfile();
  const navigate = useNavigate();
  const [index, setIndex] = useState(0);

  if (!profile.data) {
    return <PageLoading />;
  }

  function done() {
    finish.mutate({ onboarded: true }, { onSuccess: () => void navigate("/board") });
  }

  const step = STEPS[index];
  const last = index === STEPS.length - 1;
  const next = () => (last ? done() : setIndex(index + 1));
  const Icon = step?.icon;

  return (
    <Page width="narrow" className="max-w-2xl lg:pt-6">
      <div className="flex flex-col gap-3">
        <p className="text-sm font-medium text-muted-foreground">
          Setting up, step {index + 1} of {STEPS.length}
        </p>
        <Progress index={index} />
      </div>
      {step && (
        <Card key={index} className="gap-0 shadow-sm sm:[--card-spacing:--spacing(6)]">
          <CardHeader className="pb-(--card-spacing)">
            <div className="flex items-start gap-3">
              {Icon && (
                <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-accent text-accent-foreground">
                  <Icon className="size-5" aria-hidden="true" />
                </span>
              )}
              <div className="flex min-w-0 flex-col gap-1">
                <h1 className="font-heading text-xl font-semibold tracking-tight">{step.title}</h1>
                <CardDescription>{step.description}</CardDescription>
              </div>
            </div>
          </CardHeader>
          <CardContent className="border-t pt-(--card-spacing)">{step.render(profile.data, next)}</CardContent>
        </Card>
      )}
      {finish.isError && <ErrorAlert>{finish.error.message}</ErrorAlert>}
      <div className="flex justify-between gap-2">
        <Button variant="ghost" disabled={index === 0} onClick={() => setIndex(index - 1)}>
          <ArrowLeftIcon aria-hidden="true" />
          Back
        </Button>
        <Button variant="ghost" className="text-muted-foreground" onClick={done}>
          Skip the rest
        </Button>
      </div>
    </Page>
  );
}
