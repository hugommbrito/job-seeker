import { ArrowDownIcon, ArrowUpIcon, PencilIcon, PlusIcon, Trash2Icon } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import {
  type Bullet,
  type Role,
  useAddBullet,
  useDeleteBullet,
  useDeleteRole,
  useRoles,
  useUpdateBullet,
} from "@/api/experience";
import { type Track, useTracks } from "@/api/profile";
import { useCanWrite } from "@/auth/user";
import { AuditCard } from "@/components/experience/AuditCard";
import { BulletForm } from "@/components/experience/BulletForm";
import { RoleDialog } from "@/components/experience/RoleDialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  EVIDENCE_LABELS,
  EVIDENCE_LEVELS,
  EVIDENCE_MEANING,
  formatPeriod,
  KIND_LABELS,
} from "@/lib/experience";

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
      <li>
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
    <li className="flex items-start justify-between gap-2">
      <div className="flex min-w-0 flex-col gap-1">
        {/* The user's own words, rendered as text. */}
        <p className="whitespace-pre-wrap">
          <Badge variant="secondary" className="mr-2 align-middle">
            {EVIDENCE_LABELS[bullet.evidence_level]}
          </Badge>
          {bullet.text}
        </p>
        {details.length > 0 && <p className="text-xs text-muted-foreground">{details.join(" · ")}</p>}
      </div>
      {canWrite && (
        <div className="flex shrink-0 gap-0.5">
          <Button
            variant="ghost"
            size="icon-xs"
            aria-label="Move up"
            disabled={isFirst || update.isPending}
            onClick={() => update.mutate({ id: bullet.id, changes: { position: bullet.position - 1 } })}
          >
            <ArrowUpIcon />
          </Button>
          <Button
            variant="ghost"
            size="icon-xs"
            aria-label="Move down"
            disabled={isLast || update.isPending}
            onClick={() => update.mutate({ id: bullet.id, changes: { position: bullet.position + 1 } })}
          >
            <ArrowDownIcon />
          </Button>
          <Button variant="ghost" size="icon-xs" aria-label="Edit bullet" onClick={() => setEditing(true)}>
            <PencilIcon />
          </Button>
          <Button
            variant="ghost"
            size="icon-xs"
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
    <Card>
      <CardHeader>
        <div className="flex items-start justify-between gap-2">
          <div className="flex min-w-0 flex-col gap-1">
            <CardTitle>
              {role.title}
              <span className="font-normal text-muted-foreground"> · {role.organisation}</span>
            </CardTitle>
            <p className="text-sm text-muted-foreground">{facts.join(" · ")}</p>
          </div>
          {canWrite && (
            <div className="flex shrink-0 gap-0.5">
              <RoleDialog role={role}>
                <Button variant="ghost" size="icon-xs" aria-label={`Edit ${role.title}`}>
                  <PencilIcon />
                </Button>
              </RoleDialog>
              <Button
                variant="ghost"
                size="icon-xs"
                aria-label={`Remove ${role.title}`}
                onClick={() => setConfirming(true)}
              >
                <Trash2Icon />
              </Button>
            </div>
          )}
        </div>
      </CardHeader>
      <CardContent className="flex flex-col gap-3 text-sm">
        {confirming && (
          <div role="alertdialog" aria-label="Remove role" className="flex flex-wrap items-center gap-2 rounded-lg border p-2">
            <span>
              Remove this role
              {role.bullets.length > 0 && ` and its ${role.bullets.length} bullet(s)`}?
            </span>
            <Button size="sm" variant="destructive" onClick={() => remove.mutate(role.id)}>
              Remove
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setConfirming(false)}>
              Keep
            </Button>
          </div>
        )}
        {role.bullets.length === 0 && !adding && (
          <p className="text-muted-foreground">No bullets yet.</p>
        )}
        <ul className="flex flex-col gap-3">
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
            <div>
              <Button size="sm" variant="outline" onClick={() => setAdding(true)}>
                <PlusIcon /> Add bullet
              </Button>
            </div>
          ))}
      </CardContent>
    </Card>
  );
}

export function ExperiencePage() {
  const roles = useRoles();
  const tracks = useTracks();
  const canWrite = useCanWrite();

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4 p-4">
      <div className="flex items-center justify-between gap-2">
        <h1 className="font-heading text-lg font-semibold">Experience</h1>
        {canWrite && (
          <div className="flex gap-2">
            <Button size="sm" variant="outline" asChild>
              <Link to="/experience/import">Read a document</Link>
            </Button>
            <RoleDialog>
              <Button size="sm">
                <PlusIcon /> Add role
              </Button>
            </RoleDialog>
          </div>
        )}
      </div>
      <p className="text-sm text-muted-foreground">
        What you have done, one bullet at a time. Postings are judged against this, and a tailored
        CV is only ever built from it, so each bullet says how you were involved:{" "}
        {EVIDENCE_LEVELS.map(
          (level) => `${EVIDENCE_LABELS[level].toLowerCase()} (${EVIDENCE_MEANING[level]})`,
        ).join(", ")}
        .
      </p>
      {roles.isPending && <p className="text-sm text-muted-foreground">Loading…</p>}
      {roles.isError && (
        <p role="alert" className="text-sm text-destructive">
          {roles.error.message}
        </p>
      )}
      {roles.isSuccess && roles.data.length === 0 && (
        <p className="py-8 text-center text-sm text-muted-foreground">
          Nothing here yet. Start with your current or latest role.
        </p>
      )}
      <AuditCard />
      {roles.data?.map((role) => (
        <RoleCard key={role.id} role={role} tracks={tracks.data ?? []} />
      ))}
    </div>
  );
}
