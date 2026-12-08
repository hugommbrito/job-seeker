import { type FormEvent, useState } from "react";

import type { CvDetails } from "@/api/help";
import { FormError } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { splitList } from "@/lib/lists";

/** What a CV says above the experience: always the person's own words, never generated. */
export function DetailsForm({
  formId,
  details,
  pending,
  error,
  submitLabel,
  onSubmit,
}: {
  formId: string;
  details: CvDetails;
  pending: boolean;
  error: Error | null;
  submitLabel: string;
  onSubmit: (details: CvDetails) => void;
}) {
  const [draft, setDraft] = useState({
    name: details.name ?? "",
    headline: details.headline ?? "",
    location: details.location ?? "",
    email: details.email ?? "",
    phone: details.phone ?? "",
    links: (details.links ?? []).join(", "),
    languages: (details.languages ?? []).join(", "),
    summary: details.summary ?? "",
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    onSubmit({
      ...draft,
      links: splitList(draft.links),
      languages: splitList(draft.languages),
    });
  }

  const field = (name: keyof typeof draft, label: string, placeholder = "") => (
    <div className="flex flex-col gap-1.5">
      <Label htmlFor={`${formId}-${name}`}>{label}</Label>
      <Input
        id={`${formId}-${name}`}
        placeholder={placeholder}
        value={draft[name]}
        onChange={(event) => setDraft({ ...draft, [name]: event.target.value })}
      />
    </div>
  );

  return (
    // Two columns where the form itself has the room: it sits in a page section and in settings.
    <form id={formId} onSubmit={submit} className="@container flex flex-col gap-4 text-sm">
      <div className="grid gap-4 @md:grid-cols-2">
        {field("name", "Your name")}
        {field("headline", "Headline", "Data analyst")}
        {field("location", "City", "Toronto, ON")}
        {field("email", "Email")}
        {field("phone", "Phone")}
        {field("links", "Links, separated by commas", "github.com/you")}
        {field("languages", "Languages, separated by commas", "English (native), French (B2)")}
      </div>
      <div className="flex flex-col gap-1.5">
        <Label htmlFor={`${formId}-summary`}>Summary</Label>
        <Textarea
          id={`${formId}-summary`}
          rows={3}
          aria-describedby={`${formId}-summary-hint`}
          value={draft.summary}
          onChange={(event) => setDraft({ ...draft, summary: event.target.value })}
        />
        <p id={`${formId}-summary-hint`} className="text-xs text-muted-foreground">
          Printed as one paragraph. A tailored CV may propose another for its posting, from these words and your
          bullets.
        </p>
      </div>
      {error && <FormError>{error.message}</FormError>}
      <div>
        <Button type="submit" disabled={pending}>
          {submitLabel}
        </Button>
      </div>
    </form>
  );
}
