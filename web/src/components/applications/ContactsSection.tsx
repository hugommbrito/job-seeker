import { Trash2Icon } from "lucide-react";
import { type FormEvent, useState } from "react";

import {
  type ApplicationDetail,
  type ContactInput,
  useAddContact,
  useDeleteContact,
} from "@/api/applications";
import { useCanWrite } from "@/auth/user";
import { FormError } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

const EMPTY: ContactInput = { name: "", role: "", email: "", phone: "", profile_url: "", notes: "" };

export function ContactsSection({ application }: { application: ApplicationDetail }) {
  const canWrite = useCanWrite();
  const add = useAddContact(application.id);
  const remove = useDeleteContact(application.id);
  const [draft, setDraft] = useState<ContactInput>(EMPTY);

  function submit(event: FormEvent) {
    event.preventDefault();
    add.mutate(draft, { onSuccess: () => setDraft(EMPTY) });
  }

  function field(name: keyof ContactInput) {
    return {
      id: `contact-${name}`,
      value: draft[name] ?? "",
      onChange: (event: { target: { value: string } }) =>
        setDraft({ ...draft, [name]: event.target.value }),
    };
  }

  return (
    <div className="flex flex-col gap-4 text-sm">
      {application.contacts.length === 0 && (
        <p className="text-muted-foreground">No contacts yet.</p>
      )}
      {application.contacts.length > 0 && (
        <ul className="flex flex-col divide-y">
          {application.contacts.map((contact) => (
            <li key={contact.id} className="flex items-start gap-3 py-3 first:pt-0 last:pb-0">
              <span
                aria-hidden="true"
                className="flex size-8 shrink-0 items-center justify-center rounded-full bg-primary/10 font-heading text-xs font-semibold text-primary uppercase dark:bg-primary/20"
              >
                {contact.name.charAt(0)}
              </span>
              <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                <span className="font-medium break-words">
                  {contact.name}
                  {contact.role && <span className="font-normal text-muted-foreground">, {contact.role}</span>}
                </span>
                <span className="flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-muted-foreground empty:hidden">
                  {contact.email && (
                    <a className="link min-w-0 break-all" href={`mailto:${contact.email}`}>
                      {contact.email}
                    </a>
                  )}
                  {contact.phone && <span className="tabular-nums">{contact.phone}</span>}
                  {contact.profile_url && (
                    <a
                      className="link"
                      href={contact.profile_url}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      Profile
                    </a>
                  )}
                </span>
              </div>
              {canWrite && (
                <Button
                  variant="ghost"
                  size="icon-xs"
                  className="text-muted-foreground hover:text-destructive"
                  aria-label={`Remove ${contact.name}`}
                  onClick={() => remove.mutate(contact.id)}
                >
                  <Trash2Icon />
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {canWrite && (
        // Two columns only where the form itself has the room, not the whole screen.
        <form
          onSubmit={submit}
          className="@container flex flex-col gap-3 rounded-lg border bg-muted/40 p-3 dark:bg-muted/20"
        >
          <div className="grid gap-3 @sm:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="contact-name" className="text-xs">
                Name
              </Label>
              <Input required maxLength={200} className="bg-card" {...field("name")} />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="contact-role" className="text-xs">
                Role
              </Label>
              <Input
                maxLength={200}
                placeholder="Recruiter, hiring manager…"
                className="bg-card"
                {...field("role")}
              />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="contact-email" className="text-xs">
                Email
              </Label>
              <Input type="email" maxLength={254} className="bg-card" {...field("email")} />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="contact-phone" className="text-xs">
                Phone
              </Label>
              <Input type="tel" maxLength={50} className="bg-card" {...field("phone")} />
            </div>
            <div className="flex flex-col gap-1.5 @sm:col-span-2">
              <Label htmlFor="contact-profile_url" className="text-xs">
                Profile URL
              </Label>
              <Input
                type="url"
                maxLength={500}
                placeholder="https://"
                className="bg-card"
                {...field("profile_url")}
              />
            </div>
          </div>
          {add.isError && <FormError>{add.error.message}</FormError>}
          <div>
            <Button type="submit" size="sm" disabled={add.isPending}>
              Add contact
            </Button>
          </div>
        </form>
      )}
    </div>
  );
}
