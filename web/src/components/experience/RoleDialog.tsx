import { type FormEvent, type ReactNode, useState } from "react";

import { type Role, type RoleInput, useCreateRole, useUpdateRole } from "@/api/experience";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { KIND_LABELS, PARTIAL_DATE, ROLE_KINDS } from "@/lib/experience";

const EMPTY: RoleInput = {
  kind: "work",
  title: "",
  organisation: "",
  location: "",
  started: "",
  ended: "",
  is_current: false,
  summary: "",
};

function fromRole(role: Role): RoleInput {
  return {
    kind: role.kind,
    title: role.title,
    organisation: role.organisation,
    location: role.location,
    started: role.started,
    ended: role.ended,
    is_current: role.is_current,
    summary: role.summary,
  };
}

function Form({ role, onDone }: { role?: Role; onDone: () => void }) {
  const create = useCreateRole();
  const update = useUpdateRole(role?.id ?? 0);
  const save = role ? update : create;
  const [draft, setDraft] = useState<RoleInput>(role ? fromRole(role) : EMPTY);

  function submit(event: FormEvent) {
    event.preventDefault();
    save.mutate({ ...draft, ended: draft.is_current ? "" : draft.ended }, { onSuccess: onDone });
  }

  function text(name: "title" | "organisation" | "location" | "started" | "ended") {
    return {
      id: `role-${name}`,
      value: draft[name],
      onChange: (event: { target: { value: string } }) =>
        setDraft({ ...draft, [name]: event.target.value }),
    };
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-4">
      <DialogHeader>
        <DialogTitle>{role ? "Edit the role" : "Add a role"}</DialogTitle>
        <DialogDescription>
          A job, a degree, a project. Dates can be a year or a year and month, whichever you know.
        </DialogDescription>
      </DialogHeader>
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="role-title">Title</Label>
          <Input required maxLength={200} {...text("title")} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="role-organisation">Organisation</Label>
          <Input required maxLength={200} {...text("organisation")} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="role-kind">Kind</Label>
          <NativeSelect
            id="role-kind"
            className="w-full"
            value={draft.kind}
            onChange={(event) => setDraft({ ...draft, kind: event.target.value as RoleInput["kind"] })}
          >
            {ROLE_KINDS.map((kind) => (
              <NativeSelectOption key={kind} value={kind}>
                {KIND_LABELS[kind]}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="role-location">Location</Label>
          <Input maxLength={200} {...text("location")} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="role-started">Started</Label>
          <Input placeholder="2021 or 2021-03" pattern={PARTIAL_DATE} {...text("started")} />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="role-ended">Ended</Label>
          <Input
            placeholder="2023 or 2023-08"
            pattern={PARTIAL_DATE}
            disabled={draft.is_current}
            {...text("ended")}
            value={draft.is_current ? "" : draft.ended}
          />
        </div>
        <div className="flex items-center gap-2 sm:col-span-2">
          <Checkbox
            id="role-current"
            checked={draft.is_current}
            onCheckedChange={(on) => setDraft({ ...draft, is_current: on === true })}
          />
          <Label htmlFor="role-current" className="font-normal">
            I am in this role now
          </Label>
        </div>
      </div>
      {save.isError && (
        <p role="alert" className="text-sm text-destructive">
          {save.error.message}
        </p>
      )}
      <DialogFooter>
        <Button type="submit" disabled={save.isPending}>
          {save.isPending ? "Saving…" : "Save"}
        </Button>
      </DialogFooter>
    </form>
  );
}

/** Add a role, or edit `role`. The trigger is whatever button the caller passes. */
export function RoleDialog({ role, children }: { role?: Role; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>{children}</DialogTrigger>
      <DialogContent className="max-h-[90svh] overflow-y-auto sm:max-w-xl">
        {/* Mounted only while open, so each opening starts from the role as it is now. */}
        {open && <Form role={role} onDone={() => setOpen(false)} />}
      </DialogContent>
    </Dialog>
  );
}
