import { type FormEvent, useState } from "react";

import { type MailSender, useAddSender, useDecideSender, useMailSenders } from "@/api/mail";
import { FormError } from "@/components/layout/States";
import { INSET } from "@/components/settings/Sections";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";

/** A small heading over a list inside a section. */
const SUBHEAD = "text-xs font-semibold tracking-wide text-muted-foreground uppercase";

function Suggested({ sender }: { sender: MailSender }) {
  const decide = useDecideSender();
  return (
    <li className={cn("flex flex-col gap-2 p-3", INSET)}>
      <span className="font-medium break-all">{sender.value}</span>
      <span className="text-xs break-words text-muted-foreground">
        {sender.matched} {sender.matched === 1 ? "message looks" : "messages look"} like they are about
        a job
        {sender.subjects.length > 0 && `, such as: ${sender.subjects.map((subject) => `“${subject}”`).join(", ")}`}.
      </span>
      <span className="flex flex-wrap gap-2">
        <Button
          disabled={decide.isPending}
          onClick={() => decide.mutate({ id: sender.id, status: "approved" })}
        >
          Read its mail
        </Button>
        <Button
          variant="ghost"
          disabled={decide.isPending}
          onClick={() => decide.mutate({ id: sender.id, status: "declined" })}
        >
          Not about jobs
        </Button>
      </span>
    </li>
  );
}

function AddSender() {
  const add = useAddSender();
  const [value, setValue] = useState("");
  function submit(event: FormEvent) {
    event.preventDefault();
    add.mutate(value, { onSuccess: () => setValue("") });
  }
  return (
    <form onSubmit={submit} className="flex flex-col gap-1.5">
      <Label htmlFor="mail-sender">Read mail from another sender</Label>
      <div className="flex flex-wrap gap-2">
        <Input
          id="mail-sender"
          className="w-auto min-w-48 flex-1"
          placeholder="example.com or recruiter@example.com"
          value={value}
          onChange={(event) => setValue(event.target.value)}
        />
        <Button type="submit" variant="outline" disabled={!value.trim() || add.isPending}>
          Add
        </Button>
      </div>
      {add.error && <FormError>{add.error.message}</FormError>}
    </form>
  );
}

/** Senders beyond the application systems and your companies: suggested, approved, added. */
export function SendersList() {
  const senders = useMailSenders();
  const decide = useDecideSender();
  const suggested = senders.data?.filter((sender) => sender.status === "suggested") ?? [];
  const approved = senders.data?.filter((sender) => sender.status === "approved") ?? [];
  return (
    <div className="flex flex-col gap-4">
      {suggested.length > 0 && (
        <div className="flex flex-col gap-2">
          <p className={SUBHEAD}>Senders that may be about jobs</p>
          <ul className="flex flex-col gap-2">
            {suggested.map((sender) => (
              <Suggested key={sender.id} sender={sender} />
            ))}
          </ul>
        </div>
      )}
      {approved.length > 0 && (
        <div className="flex flex-col gap-2">
          <p className={SUBHEAD}>Also read</p>
          <ul className="flex flex-col divide-y rounded-lg border">
            {approved.map((sender) => (
              <li key={sender.id} className="flex items-center justify-between gap-2 py-1 pr-1 pl-3">
                <span className="min-w-0 break-all">{sender.value}</span>
                <Button
                  variant="ghost"
                  size="sm"
                  className="shrink-0 text-muted-foreground"
                  disabled={decide.isPending}
                  onClick={() => decide.mutate({ id: sender.id, status: "declined" })}
                >
                  Stop reading
                </Button>
              </li>
            ))}
          </ul>
        </div>
      )}
      <AddSender />
    </div>
  );
}
