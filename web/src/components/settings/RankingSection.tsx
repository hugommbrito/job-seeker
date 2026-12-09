import { type FormEvent, useState } from "react";

import { type Profile, useUpdateProfile } from "@/api/profile";
import { Saving } from "@/components/settings/Sections";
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
  const [kept, setKept] = useState(String(Math.round((soft.different_role_factor ?? 0.5) * 100)));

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
        // A percentage on the page, a share in the profile; left empty, the default half.
        different_role_factor: kept.trim() === "" ? 0.5 : Math.min(100, Math.max(0, Number(kept) || 0)) / 100,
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
      <div className="grid gap-x-8 sm:grid-cols-2">
        {Object.entries(COMPONENT_LABELS).map(([name, label]) => (
          <div key={name} className="flex items-center justify-between gap-3 border-b border-border/60 py-2">
            <Label htmlFor={`weight-${name}`} className="leading-snug font-normal">
              {label}
            </Label>
            <Input
              id={`weight-${name}`}
              className="w-20 shrink-0 text-right tabular-nums"
              inputMode="decimal"
              value={weights[name]}
              onChange={(event) => setWeights({ ...weights, [name]: event.target.value })}
            />
          </div>
        ))}
      </div>
      <div className="grid gap-4 pt-2 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="soft-target">Salary you are aiming for (a year)</Label>
          <Input id="soft-target" inputMode="decimal" value={target} onChange={(e) => setTarget(e.target.value)} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="soft-per-day">Postings judged a day</Label>
          <Input id="soft-per-day" inputMode="numeric" value={perDay} onChange={(e) => setPerDay(e.target.value)} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="soft-kept">Score kept for another kind of work (%)</Label>
          <Input id="soft-kept" inputMode="numeric" value={kept} onChange={(e) => setKept(e.target.value)} />
          <span className="text-xs text-muted-foreground">
            When the judge finds a posting is not the kind of work your track is about, on its own words.
          </span>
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
      <Saving error={update.error} pending={update.isPending} label="Save" saved={update.isSuccess} />
    </form>
  );
}
