import { type FormEvent, useState } from "react";

import { type MailSender, useAddSender, useDecideSender, useMailSenders } from "@/api/mail";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

function Suggested({ sender }: { sender: MailSender }) {
  const decide = useDecideSender();
  return (
    <li className="flex flex-col gap-1 rounded-lg border p-3">
      <span className="font-medium">{sender.value}</span>
      <span className="text-muted-foreground">
        {sender.matched} {sender.matched === 1 ? "message looks" : "messages look"} like they are about
        a job
        {sender.subjects.length > 0 && `, such as: ${sender.subjects.map((subject) => `“${subject}”`).join(", ")}`}.
      </span>
      <span className="flex flex-wrap gap-2">
        <Button
          size="sm"
          disabled={decide.isPending}
          onClick={() => decide.mutate({ id: sender.id, status: "approved" })}
        >
          Read its mail
        </Button>
        <Button
          variant="ghost"
          size="sm"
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
          className="w-auto flex-1"
          placeholder="example.com or recruiter@example.com"
          value={value}
          onChange={(event) => setValue(event.target.value)}
        />
        <Button type="submit" size="sm" variant="outline" disabled={!value.trim() || add.isPending}>
          Add
        </Button>
      </div>
      {add.error && (
        <p role="alert" className="text-destructive">
          {add.error.message}
        </p>
      )}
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
    <div className="flex flex-col gap-3">
      {suggested.length > 0 && (
        <div className="flex flex-col gap-2">
          <p className="font-medium">Senders that may be about jobs</p>
          <ul className="flex flex-col gap-2">
            {suggested.map((sender) => (
              <Suggested key={sender.id} sender={sender} />
            ))}
          </ul>
        </div>
      )}
      {approved.length > 0 && (
        <div className="flex flex-col gap-1">
          <p className="font-medium">Also read</p>
          <ul className="flex flex-col gap-1">
            {approved.map((sender) => (
              <li key={sender.id} className="flex flex-wrap items-center gap-2">
                <span>{sender.value}</span>
                <Button
                  variant="ghost"
                  size="sm"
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
