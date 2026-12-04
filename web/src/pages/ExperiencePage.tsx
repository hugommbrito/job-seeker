import { ArrowDownIcon, ArrowUpIcon, FileUserIcon, PencilIcon, PlusIcon, Trash2Icon } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import {
  type Bullet,
  type EvidenceLevel,
  type Role,
  useAddBullet,
  useDeleteBullet,
  useDeleteRole,
  useRoles,
  useUpdateBullet,
} from "@/api/experience";
import { type Track, useTracks } from "@/api/profile";
import { useCanWrite } from "@/auth/user";
import { Tag } from "@/components/common/Tag";
import { AuditCard } from "@/components/experience/AuditCard";
import { BulletForm } from "@/components/experience/BulletForm";
import { RoleDialog } from "@/components/experience/RoleDialog";
import { Page, PageHeader, Section } from "@/components/layout/Page";
import { EmptyState, ErrorAlert, Loading } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import {
  EVIDENCE_LABELS,
  EVIDENCE_LEVELS,
  EVIDENCE_MEANING,
  formatPeriod,
  KIND_LABELS,
} from "@/lib/experience";
import type { Tone } from "@/lib/tones";

/** The level is a claim about the person, not a status: doing the work is the strongest one. */
const EVIDENCE_TONES: Record<EvidenceLevel, Tone> = {
  hands_on: "brand",
  led: "info",
  supervised: "neutral",
};

/** Small icon buttons beside an item: there when needed, quieter than what they act on. */
const QUIET = "text-muted-foreground hover:text-foreground";

function BulletRow({
  bullet,
  tracks,
  isFirst,
  isLast,
}: {
  bullet: Bullet;
  tracks: Track[];
  isFirst: boolean;
  isLast: boolean;
}) {
  const canWrite = useCanWrite();
  const update = useUpdateBullet();
  const remove = useDeleteBullet();
  const [editing, setEditing] = useState(false);
  const trackNames = tracks.filter((track) => bullet.track_ids.includes(track.id)).map((t) => t.name);

  if (editing) {
    return (
      <li className="py-3 first:pt-0 last:pb-0">
        <BulletForm
          formId={`bullet-${bullet.id}`}
          bullet={bullet}
          tracks={tracks}
          pending={update.isPending}
          error={update.error}
          onSubmit={(changes) =>
            update.mutate({ id: bullet.id, changes }, { onSuccess: () => setEditing(false) })
          }
          onCancel={() => {
            update.reset();
            setEditing(false);
          }}
        />
      </li>
    );
  }

  const details = [
    bullet.skills.length > 0 && `Skills: ${bullet.skills.join(", ")}`,
    bullet.metrics.length > 0 && `Numbers: ${bullet.metrics.join(", ")}`,
    trackNames.length > 0 && `Tracks: ${trackNames.join(", ")}`,
  ].filter(Boolean);

  return (
    <li className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
      <div className="flex min-w-0 flex-col gap-1.5">
        {/* The user's own words, rendered as text. */}
        <p className="leading-relaxed break-words whitespace-pre-wrap">{bullet.text}</p>
        {/* Inline, so a long line of details wraps beside the level instead of under it. */}
        <div className="text-xs leading-6 break-words text-muted-foreground">
          <Tag tone={EVIDENCE_TONES[bullet.evidence_level]} className="mr-2 align-middle">
            {EVIDENCE_LABELS[bullet.evidence_level]}
          </Tag>
          {details.length > 0 && <span>{details.join(" · ")}</span>}
        </div>
      </div>
      {canWrite && (
        <div className="-ml-1 flex shrink-0 gap-0.5 sm:ml-0">
          <Button
            variant="ghost"
            size="icon-sm"
            className={QUIET}
            aria-label="Move up"
            disabled={isFirst || update.isPending}
            onClick={() => update.mutate({ id: bullet.id, changes: { position: bullet.position - 1 } })}
          >
            <ArrowUpIcon />
          </Button>
          <Button
            variant="ghost"
            size="icon-sm"
            className={QUIET}
            aria-label="Move down"
            disabled={isLast || update.isPending}
            onClick={() => update.mutate({ id: bullet.id, changes: { position: bullet.position + 1 } })}
          >
            <ArrowDownIcon />
          </Button>
          <Button
            variant="ghost"
            size="icon-sm"
            className={QUIET}
            aria-label="Edit bullet"
            onClick={() => setEditing(true)}
          >
            <PencilIcon />
          </Button>
          <Button
            variant="ghost"
            size="icon-sm"
            className="text-muted-foreground hover:text-destructive"
            aria-label="Remove bullet"
            onClick={() => remove.mutate(bullet.id)}
          >
            <Trash2Icon />
          </Button>
        </div>
      )}
    </li>
  );
}

function RoleCard({ role, tracks }: { role: Role; tracks: Track[] }) {
  const canWrite = useCanWrite();
  const add = useAddBullet(role.id);
  const remove = useDeleteRole();
  const [adding, setAdding] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const facts = [formatPeriod(role), role.location, KIND_LABELS[role.kind]].filter(Boolean);

  return (
    <Section
      title={
        <>
          {role.title}
          <span className="font-normal text-muted-foreground"> · {role.organisation}</span>
        </>
      }
      description={facts.join(" · ")}
      actions={
        canWrite && (
          <div className="flex gap-0.5">
            <RoleDialog role={role}>
              <Button variant="ghost" size="icon-sm" className={QUIET} aria-label={`Edit ${role.title}`}>
                <PencilIcon />
              </Button>
            </RoleDialog>
            <Button
              variant="ghost"
              size="icon-sm"
              className="text-muted-foreground hover:text-destructive"
              aria-label={`Remove ${role.title}`}
              onClick={() => setConfirming(true)}
            >
              <Trash2Icon />
            </Button>
          </div>
        )
      }
      contentClassName="flex flex-col gap-4"
    >
      {confirming && (
        <div
          role="alertdialog"
          aria-label="Remove role"
          className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-destructive/25 bg-destructive/5 px-3 py-2.5"
        >
          <span className="mr-auto">
            Remove this role
            {role.bullets.length > 0 && ` and its ${role.bullets.length} bullet(s)`}?
          </span>
          <div className="flex gap-2">
            <Button size="sm" variant="destructive" onClick={() => remove.mutate(role.id)}>
              Remove
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setConfirming(false)}>
              Keep
            </Button>
          </div>
        </div>
      )}
      {role.bullets.length === 0 && !adding && <p className="text-muted-foreground">No bullets yet.</p>}
      <ul className="flex flex-col divide-y empty:hidden">
        {role.bullets.map((bullet, index) => (
          <BulletRow
            key={bullet.id}
            bullet={bullet}
            tracks={tracks}
            isFirst={index === 0}
            isLast={index === role.bullets.length - 1}
          />
        ))}
      </ul>
      {canWrite &&
        (adding ? (
          <BulletForm
            formId={`role-${role.id}-new`}
            tracks={tracks}
            pending={add.isPending}
            error={add.error}
            onSubmit={(input) => add.mutate(input, { onSuccess: () => setAdding(false) })}
            onCancel={() => {
              add.reset();
              setAdding(false);
            }}
          />
        ) : (
          <div className={role.bullets.length > 0 ? "border-t pt-3" : undefined}>
            <Button size="sm" variant="ghost" className="-ml-2 text-primary hover:text-primary" onClick={() => setAdding(true)}>
              <PlusIcon /> Add bullet
            </Button>
          </div>
        ))}
    </Section>
  );
}

export function ExperiencePage() {
  const roles = useRoles();
  const tracks = useTracks();
  const canWrite = useCanWrite();

  return (
    <Page width="narrow">
      <PageHeader
        title="Experience"
        description={
          <p>
            What you have done, one bullet at a time. Postings are judged against this, and a
            tailored CV is only ever built from it, so each bullet says how you were involved:{" "}
            {EVIDENCE_LEVELS.map(
              (level) => `${EVIDENCE_LABELS[level].toLowerCase()} (${EVIDENCE_MEANING[level]})`,
            ).join(", ")}
            .
          </p>
        }
        actions={
          canWrite && (
            <>
              <Button variant="outline" asChild>
                <Link to="/experience/import">Read a document</Link>
              </Button>
              <RoleDialog>
                <Button>
                  <PlusIcon /> Add role
                </Button>
              </RoleDialog>
            </>
          )
        }
      />
      {roles.isPending && <Loading />}
      {roles.isError && <ErrorAlert>{roles.error.message}</ErrorAlert>}
      {roles.isSuccess && roles.data.length === 0 && (
        <EmptyState icon={FileUserIcon} title="Nothing here yet.">
          Start with your current or latest role.
        </EmptyState>
      )}
      <AuditCard />
      {roles.data?.map((role) => (
        <RoleCard key={role.id} role={role} tracks={tracks.data ?? []} />
      ))}
    </Page>
  );
}
