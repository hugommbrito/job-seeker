import { CircleCheckIcon } from "lucide-react";

import { type AuditItem, useAudit, useMarkAuditItem } from "@/api/experience";
import { useCanWrite } from "@/auth/user";
import { Tag } from "@/components/common/Tag";
import { Section } from "@/components/layout/Page";
import { FormError } from "@/components/layout/States";
import { Checkbox } from "@/components/ui/checkbox";
import { cn } from "@/lib/utils";

const FIELD_LABELS: Record<AuditItem["field"], string> = {
  title: "Title",
  started: "Start date",
  ended: "End date",
};

function AuditRow({ item }: { item: AuditItem }) {
  const canWrite = useCanWrite();
  const mark = useMarkAuditItem();
  const id = `audit-${item.key.slice(0, 12)}`;

  return (
    <li className="flex items-start gap-3 py-3 first:pt-0 last:pb-0">
      <Checkbox
        id={id}
        className="mt-0.5"
        checked={item.checked}
        disabled={!canWrite || mark.isPending}
        onCheckedChange={(value) => mark.mutate({ key: item.key, checked: value === true })}
        aria-label={`Seen: ${FIELD_LABELS[item.field]} at ${item.organisation}`}
      />
      <div className={cn("flex min-w-0 flex-col gap-1.5", item.checked && "text-muted-foreground")}>
        {/* The person's own words and the documents' words, rendered as text. */}
        <label htmlFor={id} className="font-medium break-words">
          {FIELD_LABELS[item.field]} · {item.title} at {item.organisation}
        </label>
        <ul className="flex flex-col gap-0.5 text-xs">
          {item.values.map((value) => (
            <li key={value.source} className="break-words">
              <span className="text-muted-foreground">{value.source}:</span> {value.value}
            </li>
          ))}
        </ul>
        {mark.isError && <FormError className="text-xs">{mark.error.message}</FormError>}
      </div>
    </li>
  );
}

/** Where the bank and the documents read into it disagree. Hidden until there are two sources. */
export function AuditCard() {
  const audit = useAudit();
  if (!audit.isSuccess || audit.data.sources.length < 2) return null;
  const { items } = audit.data;
  const open = items.filter((item) => !item.checked).length;

  return (
    <Section
      title="Do your sources agree?"
      description={
        <>
          Compared: {audit.data.sources.join("; ")}. A recruiter who reads your CV and then your
          profile notices a date or a title that differs. Fix it where it is wrong, or tick it off
          once you have looked.
        </>
      }
      contentClassName="flex flex-col gap-4"
    >
      {items.length === 0 ? (
        <p className="flex items-center gap-2 text-muted-foreground">
          <CircleCheckIcon className="size-4 shrink-0 text-success" aria-hidden="true" />
          They agree on every role&apos;s title and dates.
        </p>
      ) : (
        <>
          <div>
            <Tag tone={open === 0 ? "success" : "warning"}>
              {open === 0 ? "Every difference is ticked off." : `${open} of ${items.length} to look at.`}
            </Tag>
          </div>
          <ul className="flex flex-col divide-y">
            {items.map((item) => (
              <AuditRow key={item.key} item={item} />
            ))}
          </ul>
        </>
      )}
    </Section>
  );
}
