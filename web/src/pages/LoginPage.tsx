import { InboxIcon, ListChecksIcon, SparklesIcon } from "lucide-react";
import { type FormEvent, useState } from "react";

import { useDemoLogin, useLogin, useSignInOptions } from "@/auth/session";
import { FormError } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

const POINTS = [
  { icon: SparklesIcon, text: "Postings ranked against your own experience, with every score explained." },
  { icon: ListChecksIcon, text: "Every application tracked, from the first save to the last reply." },
  { icon: InboxIcon, text: "Replies read for you, and nothing changes until you approve it." },
];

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
        className="relative hidden overflow-hidden bg-primary p-12 text-primary-foreground lg:flex lg:flex-col lg:justify-between"
      >
        <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_20%_0%,oklch(1_0_0/0.18),transparent_55%),radial-gradient(circle_at_100%_100%,oklch(0_0_0/0.25),transparent_50%)]" />
        <div className="pointer-events-none absolute inset-0 bg-[linear-gradient(oklch(1_0_0/0.06)_1px,transparent_1px),linear-gradient(90deg,oklch(1_0_0/0.06)_1px,transparent_1px)] bg-[size:48px_48px] [mask-image:linear-gradient(to_bottom,black,transparent_85%)]" />
        <div className="relative flex items-center gap-2.5 font-heading text-lg font-bold tracking-tight">
          <span className="flex size-9 items-center justify-center rounded-xl bg-primary-foreground/15 ring-1 ring-primary-foreground/25">
            <Mark className="size-6" />
          </span>
          job-seeker
        </div>
        <div className="relative flex max-w-md flex-col gap-8">
          <p className="font-heading text-3xl leading-tight font-semibold tracking-tight">
            A calmer way to run a job search.
          </p>
          <ul className="flex flex-col gap-4">
            {POINTS.map(({ icon: Icon, text }) => (
              <li key={text} className="flex items-start gap-3 text-sm leading-relaxed text-primary-foreground/85">
                <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-lg bg-primary-foreground/12 ring-1 ring-primary-foreground/20">
                  <Icon className="size-4" />
                </span>
                {text}
              </li>
            ))}
          </ul>
        </div>
        <p className="relative text-xs text-primary-foreground/70">Self-hosted. Your data stays yours.</p>
      </section>

      <div className="flex items-center justify-center px-4 py-12 sm:px-8">
        <div className="flex w-full max-w-sm flex-col gap-8">
          <div className="flex flex-col gap-2">
            <span className="mb-4 flex size-10 items-center justify-center rounded-xl bg-primary text-primary-foreground shadow-md lg:hidden">
              <Mark className="size-6" />
            </span>
            <h1 className="font-heading text-2xl font-semibold tracking-tight">job-seeker</h1>
            <p className="text-sm text-muted-foreground">Sign in to your account.</p>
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
