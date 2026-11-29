import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import {
  type BankImport,
  type EvidenceLevel,
  type ImportItem,
  type ProposedRole,
  type Role,
  type RoleKind,
  useDiscardImport,
  useImport,
  useReadImportAgain,
  useRoles,
  useSaveImport,
} from "@/api/experience";
import { useCanWrite } from "@/auth/user";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { Textarea } from "@/components/ui/textarea";
import {
  EVIDENCE_LABELS,
  EVIDENCE_LEVELS,
  EVIDENCE_MEANING,
  formatPeriod,
  importErrorMessage,
  KIND_LABELS,
  PARTIAL_DATE,
} from "@/lib/experience";
import { splitList } from "@/lib/lists";

interface DraftBullet {
  keep: boolean;
  text: string;
  /** Empty until the person chooses: a proposal with no level never gets one by default. */
  level: EvidenceLevel | "";
  skills: string;
  metrics: string;
  verbatim: boolean;
}

interface DraftRole {
  keep: boolean;
  /** "new", or the id of a role already in the bank that the bullets are added to. */
  destination: string;
  kind: RoleKind;
  title: string;
  organisation: string;
  location: string;
  started: string;
  ended: string;
  is_current: boolean;
  issues: string[];
  bullets: DraftBullet[];
}

const same = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase();

function draftFrom(proposed: ProposedRole, bank: Role[]): DraftRole {
  // The same job from a second document belongs with the role already there. Only a suggestion.
  const match = bank.find(
    (role) => same(role.title, proposed.title) && same(role.organisation, proposed.organisation),
  );
  return {
    keep: true,
    destination: match ? String(match.id) : "new",
    kind: proposed.kind,
    title: proposed.title,
    organisation: proposed.organisation,
    location: proposed.location,
    started: proposed.started,
    ended: proposed.ended,
    is_current: proposed.is_current,
    issues: proposed.issues,
    bullets: proposed.bullets.map((bullet) => ({
      // What was not found word for word starts unticked: keeping it is a decision.
      keep: bullet.verbatim,
      text: bullet.text,
      level: bullet.evidence_level ?? "",
      skills: bullet.skills.join(", "),
      metrics: bullet.metrics.join(", "),
      verbatim: bullet.verbatim,
    })),
  };
}

function toItems(drafts: DraftRole[]): ImportItem[] {
  const items: ImportItem[] = [];
  for (const draft of drafts) {
    if (!draft.keep) continue;
    const bullets = draft.bullets
      .filter((bullet) => bullet.keep && bullet.level)
      .map((bullet) => ({
        text: bullet.text,
        evidence_level: bullet.level as EvidenceLevel,
        skills: splitList(bullet.skills),
        metrics: splitList(bullet.metrics),
        track_ids: [],
      }));
    if (draft.destination === "new") {
      items.push({
        role: {
          kind: draft.kind,
          title: draft.title,
          organisation: draft.organisation,
          location: draft.location,
          started: draft.started,
          ended: draft.is_current ? "" : draft.ended,
          is_current: draft.is_current,
          summary: "",
        },
        bullets,
      });
    } else if (bullets.length > 0) {
      items.push({ role_id: Number(draft.destination), bullets });
    }
  }
  return items;
}

const ISSUE_NOTES: Record<string, string> = {
  title: "The title was not found word for word in the document.",
  organisation: "The organisation was not found word for word in the document.",
  location: "A location was proposed that the document does not give; it was left out.",
  dates: "The dates could not be confirmed from the document; they were left out.",
};

function RoleReview({
  index,
  draft,
  bank,
  onChange,
}: {
  index: number;
  draft: DraftRole;
  bank: Role[];
  onChange: (next: DraftRole) => void;
}) {
  const id = `import-role-${index}`;
  const set = (changes: Partial<DraftRole>) => onChange({ ...draft, ...changes });
  const setBullet = (at: number, changes: Partial<DraftBullet>) =>
    set({ bullets: draft.bullets.map((bullet, i) => (i === at ? { ...bullet, ...changes } : bullet)) });
  const isNew = draft.destination === "new";

  return (
    <Card className={draft.keep ? undefined : "opacity-60"}>
      <CardHeader>
        <div className="flex items-start gap-2">
          <Checkbox
            id={`${id}-keep`}
            className="mt-1"
            checked={draft.keep}
            onCheckedChange={(on) => set({ keep: on === true })}
          />
          <div className="flex min-w-0 flex-col gap-1">
            <CardTitle>
              <Label htmlFor={`${id}-keep`} className="text-base">
                {draft.title || "Untitled"}
                <span className="font-normal text-muted-foreground"> · {draft.organisation}</span>
              </Label>
            </CardTitle>
            <p className="text-sm text-muted-foreground">
              {[formatPeriod(draft), draft.location, KIND_LABELS[draft.kind]].filter(Boolean).join(" · ")}
            </p>
          </div>
        </div>
      </CardHeader>
      {draft.keep && (
        <CardContent className="flex flex-col gap-4 text-sm">
          {draft.issues.length > 0 && (
            <ul className="flex flex-col gap-1 rounded-lg border border-destructive/40 p-2">
              {draft.issues.map((issue) => (
                <li key={issue}>{ISSUE_NOTES[issue] ?? issue}</li>
              ))}
            </ul>
          )}
          <div className="flex flex-col gap-1.5">
            <Label htmlFor={`${id}-destination`}>Where it goes</Label>
            <NativeSelect
              id={`${id}-destination`}
              className="w-full sm:w-96"
              value={draft.destination}
              onChange={(event) => set({ destination: event.target.value })}
            >
              <NativeSelectOption value="new">Add as a new role</NativeSelectOption>
              {bank.map((role) => (
                <NativeSelectOption key={role.id} value={String(role.id)}>
                  Add the bullets to: {role.title} · {role.organisation}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          </div>
          {isNew && (
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="flex flex-col gap-1.5">
                <Label htmlFor={`${id}-title`}>Title</Label>
                <Input id={`${id}-title`} required maxLength={200} value={draft.title} onChange={(e) => set({ title: e.target.value })} />
              </div>
              <div className="flex flex-col gap-1.5">
                <Label htmlFor={`${id}-organisation`}>Organisation</Label>
                <Input id={`${id}-organisation`} required maxLength={200} value={draft.organisation} onChange={(e) => set({ organisation: e.target.value })} />
              </div>
              <div className="flex flex-col gap-1.5">
                <Label htmlFor={`${id}-started`}>Started</Label>
                <Input id={`${id}-started`} placeholder="2021 or 2021-03" pattern={PARTIAL_DATE} value={draft.started} onChange={(e) => set({ started: e.target.value })} />
              </div>
              <div className="flex flex-col gap-1.5">
                <Label htmlFor={`${id}-ended`}>Ended</Label>
                <Input id={`${id}-ended`} placeholder="2023 or 2023-08" pattern={PARTIAL_DATE} disabled={draft.is_current} value={draft.is_current ? "" : draft.ended} onChange={(e) => set({ ended: e.target.value })} />
              </div>
              <div className="flex items-center gap-2 sm:col-span-2">
                <Checkbox id={`${id}-current`} checked={draft.is_current} onCheckedChange={(on) => set({ is_current: on === true })} />
                <Label htmlFor={`${id}-current`} className="font-normal">
                  I am in this role now
                </Label>
              </div>
            </div>
          )}
          <ul className="flex flex-col gap-3">
            {draft.bullets.map((bullet, at) => {
              const bulletId = `${id}-bullet-${at}`;
              return (
                <li key={at} className="flex flex-col gap-2 rounded-lg border p-3">
                  <div className="flex items-start gap-2">
                    <Checkbox
                      id={`${bulletId}-keep`}
                      className="mt-1"
                      aria-label={`Keep: ${bullet.text}`}
                      checked={bullet.keep}
                      onCheckedChange={(on) => setBullet(at, { keep: on === true })}
                    />
                    <Textarea
                      aria-label="Bullet text"
                      rows={2}
                      maxLength={1000}
                      value={bullet.text}
                      onChange={(event) => setBullet(at, { text: event.target.value })}
                    />
                  </div>
                  {!bullet.verbatim && (
                    <p>
                      <Badge variant="destructive">Check this one</Badge> These words were not found
                      as written in the document.
                    </p>
                  )}
                  {bullet.keep && (
                    <div className="grid gap-2 sm:grid-cols-3">
                      <div className="flex flex-col gap-1">
                        <Label htmlFor={`${bulletId}-level`} className="text-xs">
                          How you were involved
                        </Label>
                        <NativeSelect
                          id={`${bulletId}-level`}
                          className="w-full"
                          aria-invalid={!bullet.level}
                          value={bullet.level}
                          onChange={(event) => setBullet(at, { level: event.target.value as EvidenceLevel | "" })}
                        >
                          <NativeSelectOption value="">Choose…</NativeSelectOption>
                          {EVIDENCE_LEVELS.map((level) => (
                            <NativeSelectOption key={level} value={level}>
                              {EVIDENCE_LABELS[level]}: {EVIDENCE_MEANING[level]}
                            </NativeSelectOption>
                          ))}
                        </NativeSelect>
                      </div>
                      <div className="flex flex-col gap-1">
                        <Label htmlFor={`${bulletId}-skills`} className="text-xs">
                          Skills
                        </Label>
                        <Input id={`${bulletId}-skills`} value={bullet.skills} onChange={(event) => setBullet(at, { skills: event.target.value })} />
                      </div>
                      <div className="flex flex-col gap-1">
                        <Label htmlFor={`${bulletId}-metrics`} className="text-xs">
                          Numbers it states
                        </Label>
                        <Input id={`${bulletId}-metrics`} value={bullet.metrics} onChange={(event) => setBullet(at, { metrics: event.target.value })} />
                      </div>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </CardContent>
      )}
    </Card>
  );
}

function Proposal({ record, bank }: { record: BankImport; bank: Role[] }) {
  const navigate = useNavigate();
  const save = useSaveImport(record.id);
  const [drafts, setDrafts] = useState<DraftRole[]>(() =>
    (record.proposal?.roles ?? []).map((role) => draftFrom(role, bank)),
  );
  const kept = drafts.filter((draft) => draft.keep);
  const keptBullets = kept.flatMap((draft) => draft.bullets.filter((bullet) => bullet.keep));
  const undecided = keptBullets.filter((bullet) => !bullet.level).length;
  const items = toItems(drafts);

  if (drafts.length === 0) {
    return <p className="text-sm text-muted-foreground">No roles were found in this document.</p>;
  }
  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        save.mutate(items, { onSuccess: () => void navigate("/experience") });
      }}
    >
      <p className="text-sm text-muted-foreground">
        These are proposals. Untick what you would not say in an interview, correct what is wrong,
        and for each bullet say how you were involved: {EVIDENCE_LEVELS.map(
          (level) => `${EVIDENCE_LABELS[level].toLowerCase()} (${EVIDENCE_MEANING[level]})`,
        ).join(", ")}
        .
      </p>
      {drafts.map((draft, index) => (
        <RoleReview
          key={index}
          index={index}
          draft={draft}
          bank={bank}
          onChange={(next) => setDrafts(drafts.map((d, i) => (i === index ? next : d)))}
        />
      ))}
      {undecided > 0 && (
        <p role="status" className="text-sm">
          Choose how you were involved for {undecided} bullet(s), or untick them.
        </p>
      )}
      {save.isError && (
        <p role="alert" className="text-sm text-destructive">
          {save.error.message}
        </p>
      )}
      <div>
        <Button type="submit" disabled={save.isPending || undecided > 0 || items.length === 0}>
          {save.isPending
            ? "Saving…"
            : `Save ${keptBullets.length} bullet(s) in ${items.length} role(s)`}
        </Button>
      </div>
    </form>
  );
}

export function ReviewImportPage() {
  const id = Number(useParams().id);
  const canWrite = useCanWrite();
  const navigate = useNavigate();
  const record = useImport(id);
  const roles = useRoles();
  const readAgain = useReadImportAgain(id);
  const discard = useDiscardImport();

  if (record.isPending || roles.isPending) {
    return <p className="p-4 text-sm text-muted-foreground">Loading…</p>;
  }
  if (record.isError) {
    return (
      <p role="alert" className="p-4 text-sm">
        {record.error.message}
      </p>
    );
  }
  const data = record.data;

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4 p-4">
      <div className="flex items-center justify-between gap-2">
        <h1 className="font-heading text-lg font-semibold">{data.filename || "Pasted text"}</h1>
        <Link to="/experience" className="text-sm underline underline-offset-4">
          Back to experience
        </Link>
      </div>
      {data.status === "pending" && (
        <p role="status" className="text-sm text-muted-foreground">
          Reading the document. This can take a few minutes; the page updates by itself.
        </p>
      )}
      {data.status === "saved" && (
        <p className="text-sm text-muted-foreground">
          Reviewed and saved. What you kept is in your experience.
        </p>
      )}
      {data.status === "not_evaluated" && (
        <div className="flex flex-col gap-3 text-sm">
          <p role="alert">{importErrorMessage(data.error)}</p>
          <p className="text-muted-foreground">
            You can still add roles by hand on the experience page
            {data.text ? ", copying from the text below." : "."}
          </p>
          {canWrite && (
            <div className="flex gap-2">
              {data.text && (
                <Button size="sm" variant="outline" disabled={readAgain.isPending} onClick={() => readAgain.mutate()}>
                  Read again
                </Button>
              )}
              <Button
                size="sm"
                variant="ghost"
                onClick={() => discard.mutate(id, { onSuccess: () => void navigate("/experience/import") })}
              >
                Discard
              </Button>
            </div>
          )}
        </div>
      )}
      {data.status === "proposed" &&
        (canWrite ? (
          // Keyed on the reading, so a new one starts the review from its own proposal.
          <Proposal key={data.id} record={data} bank={roles.data ?? []} />
        ) : (
          <p className="text-sm text-muted-foreground">Reviewing is not part of the demo.</p>
        ))}
      {data.text && (
        <details className="rounded-lg border p-3 text-sm">
          <summary className="cursor-pointer font-medium">What was read from the document</summary>
          {/* The document's text, rendered as text. */}
          <pre className="mt-2 font-sans whitespace-pre-wrap">{data.text}</pre>
        </details>
      )}
    </div>
  );
}
