import { type FormEvent, useState } from "react";

import { useDemoLogin, useLogin, useSignInOptions } from "@/auth/session";
import { Evidence } from "@/components/common/Evidence";
import { ScoreFigure } from "@/components/common/Score";
import { FormError } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { Fill } from "@/lib/evidence";
import { FLAG_LABELS } from "@/lib/feed";

/** A made-up posting, judged the way the feed judges one: what it asks, and where you stand. */
const SAMPLE: { fill: Fill; verdict: string; quote: string; nice?: boolean; flag?: string }[] = [
  { fill: "full", verdict: "Met", quote: "SQL for reporting" },
  {
    fill: "half",
    verdict: "Partly",
    quote: "Hands-on experience building dashboards",
    flag: FLAG_LABELS.evidence_level,
  },
  { fill: "open", verdict: "Missing", quote: "French is an asset", nice: true },
];

/** What the app does, shown rather than described: one ranked posting, as the feed draws it. */
function SamplePosting() {
  return (
    <div className="flex flex-col gap-4 rounded-xl border bg-card p-5 text-sm text-card-foreground shadow-lg">
      <div className="flex items-start justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-1">
          <span className="text-[0.9375rem] leading-snug font-medium">Data Analyst</span>
          <span className="text-muted-foreground">Fabrikam · Toronto, ON · Hybrid</span>
          <span className="flex flex-wrap gap-x-3 pt-0.5 text-xs text-muted-foreground">
            <span>CAD 80,000 to 95,000 a year</span>
            <span>Track: Data analysis</span>
          </span>
        </div>
        <ScoreFigure score={72} />
      </div>
      <div className="flex flex-col gap-2.5 border-t pt-4">
        <span className="font-heading text-sm font-semibold">What it asks, and where you stand</span>
        <ul className="flex flex-col gap-2.5">
          {SAMPLE.map((requirement) => (
            <li key={requirement.quote} className="grid grid-cols-[5.5rem_minmax(0,1fr)] items-start gap-x-3">
              <Evidence fill={requirement.fill} className="mt-0.5">
                {requirement.verdict}
              </Evidence>
              <span className="flex flex-col gap-0.5">
                <span>
                  {requirement.quote}
                  {requirement.nice && <span className="ml-2 text-xs text-muted-foreground">nice to have</span>}
                </span>
                {requirement.flag && <span className="text-xs text-muted-foreground">{requirement.flag}</span>}
              </span>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

function Mark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 64 64" className={className} aria-hidden="true">
      <path
        d="M18 26h28a3 3 0 0 1 3 3v15a3 3 0 0 1-3 3H18a3 3 0 0 1-3-3V29a3 3 0 0 1 3-3z"
        fill="none"
        stroke="currentColor"
        strokeWidth="4"
      />
      <path
        d="M25 26v-4a3 3 0 0 1 3-3h8a3 3 0 0 1 3 3v4M15 35h34"
        fill="none"
        stroke="currentColor"
        strokeWidth="4"
        strokeLinecap="round"
      />
    </svg>
  );
}

export function LoginPage() {
  const login = useLogin();
  const demo = useDemoLogin();
  const options = useSignInOptions();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    login.mutate({ email, password });
  }

  return (
    <main className="grid min-h-svh bg-background lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]">
      {/* The brand side: only where there is room for it. */}
      <section
        aria-hidden="true"
        className="hidden border-r bg-sidebar p-12 lg:flex lg:flex-col lg:justify-between lg:gap-12"
      >
        <div className="flex items-center gap-2.5 font-heading text-base font-semibold">
          <span className="flex size-7 items-center justify-center rounded-lg bg-primary text-primary-foreground shadow-xs">
            <Mark className="size-5" />
          </span>
          job-seeker
        </div>
        <div className="flex max-w-md flex-col gap-8">
          <div className="flex flex-col gap-3">
            <p className="font-heading text-3xl leading-tight font-semibold tracking-tight">
              Postings ranked against your own experience
            </p>
            <p className="text-sm leading-relaxed text-muted-foreground">
              Every score opens into what it is made of. Every application is tracked from the first
              save to the last reply, and an email changes nothing until you approve it.
            </p>
          </div>
          <SamplePosting />
        </div>
        <p className="text-xs text-muted-foreground">Self-hosted: your data stays yours</p>
      </section>

      <div className="flex items-center justify-center px-4 py-12 sm:px-8">
        <div className="flex w-full max-w-sm flex-col gap-8">
          <div className="flex flex-col gap-2">
            <span className="mb-4 flex size-10 items-center justify-center rounded-xl bg-primary text-primary-foreground shadow-md lg:hidden">
              <Mark className="size-6" />
            </span>
            <h1 className="font-heading text-2xl font-semibold tracking-tight">job-seeker</h1>
            <p className="text-sm text-muted-foreground">Sign in to your account</p>
          </div>

          <form className="flex flex-col gap-5" onSubmit={submit}>
            <div className="flex flex-col gap-2">
              <Label htmlFor="email">Email</Label>
              <Input
                id="email"
                type="email"
                autoComplete="username"
                required
                className="h-10"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
              />
            </div>
            <div className="flex flex-col gap-2">
              <Label htmlFor="password">Password</Label>
              <Input
                id="password"
                type="password"
                autoComplete="current-password"
                required
                className="h-10"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
              />
            </div>
            {login.isError && <FormError>{login.error.message}</FormError>}
            <Button type="submit" size="lg" className="h-10" disabled={login.isPending}>
              {login.isPending ? "Signing in…" : "Sign in"}
            </Button>
          </form>

          {options.data?.demo_login && (
            <div className="flex flex-col gap-3 border-t pt-6">
              <p className="text-sm text-muted-foreground">
                Or look around a made-up job search, read only.
              </p>
              <Button
                variant="outline"
                size="lg"
                className="h-10"
                disabled={demo.isPending}
                onClick={() => demo.mutate()}
              >
                Try the demo
              </Button>
              {demo.isError && <FormError>{demo.error.message}</FormError>}
            </div>
          )}
        </div>
      </div>
    </main>
  );
}
