import { type FormEvent, useState } from "react";

import { type Profile, useUpdateProfile } from "@/api/profile";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { splitList } from "@/lib/lists";
import { COMPONENT_LABELS } from "@/lib/ranking";

export function RankingSection({ profile }: { profile: Profile }) {
  const update = useUpdateProfile();
  const soft = profile.soft;
  const [weights, setWeights] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      Object.keys(COMPONENT_LABELS).map((name) => [name, String(soft.weights?.[name] ?? 0)]),
    ),
  );
  const [target, setTarget] = useState(soft.salary_target ? String(soft.salary_target.amount) : "");
  const [domains, setDomains] = useState((soft.preferred_domains ?? []).join(", "));
  const [languages, setLanguages] = useState((soft.languages ?? []).join(", "));
  const [skills, setSkills] = useState((soft.extra_skills ?? []).join(", "));
  const [perDay, setPerDay] = useState(String(soft.judged_per_day ?? 20));

  function submit(event: FormEvent) {
    event.preventDefault();
    update.mutate({
      soft: {
        ...soft,
        weights: Object.fromEntries(
          Object.entries(weights).map(([name, value]) => [name, Number(value) || 0]),
        ),
        salary_target: target
          ? { amount: target, currency: soft.salary_target?.currency ?? "CAD", period: "year" }
          : null,
        preferred_domains: splitList(domains),
        languages: splitList(languages),
        extra_skills: splitList(skills),
        judged_per_day: Number(perDay) || 0,
      },
    });
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4 text-sm">
      <p className="text-muted-foreground">
        A posting's score is the weighted average of the things below. A weight of 0 leaves a
        thing out; the weights need not add up to anything. Changing them costs nothing: scores
        are computed again from what is already known.
      </p>
      <div className="grid gap-x-4 gap-y-2 sm:grid-cols-2">
        {Object.entries(COMPONENT_LABELS).map(([name, label]) => (
          <div key={name} className="flex items-center justify-between gap-2">
            <Label htmlFor={`weight-${name}`} className="font-normal">
              {label}
            </Label>
            <Input
              id={`weight-${name}`}
              className="w-20"
              inputMode="decimal"
              value={weights[name]}
              onChange={(event) => setWeights({ ...weights, [name]: event.target.value })}
            />
          </div>
        ))}
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="soft-target">Salary you are aiming for (a year)</Label>
          <Input id="soft-target" inputMode="decimal" value={target} onChange={(e) => setTarget(e.target.value)} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="soft-per-day">Postings judged a day</Label>
          <Input id="soft-per-day" inputMode="numeric" value={perDay} onChange={(e) => setPerDay(e.target.value)} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="soft-domains">Fields you prefer</Label>
          <Input id="soft-domains" placeholder="fintech, ai" value={domains} onChange={(e) => setDomains(e.target.value)} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="soft-languages">Languages you work in</Label>
          <Input id="soft-languages" placeholder="en, fr" value={languages} onChange={(e) => setLanguages(e.target.value)} />
        </div>
        <div className="flex flex-col gap-1.5 sm:col-span-2">
          <Label htmlFor="soft-skills">Skills beyond those on your experience</Label>
          <Input id="soft-skills" value={skills} onChange={(e) => setSkills(e.target.value)} />
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" disabled={update.isPending}>
          {update.isPending ? "Saving…" : "Save"}
        </Button>
        {update.isSuccess && !update.isPending && <span className="text-muted-foreground">Saved.</span>}
        {update.isError && (
          <p role="alert" className="text-destructive">
            {update.error.message}
          </p>
        )}
      </div>
    </form>
  );
}
