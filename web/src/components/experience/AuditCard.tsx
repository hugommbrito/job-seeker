import { type AuditItem, useAudit, useMarkAuditItem } from "@/api/experience";
import { useCanWrite } from "@/auth/user";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";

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
    <li className="flex items-start gap-3">
      <Checkbox
        id={id}
        className="mt-0.5"
        checked={item.checked}
        disabled={!canWrite || mark.isPending}
        onCheckedChange={(value) => mark.mutate({ key: item.key, checked: value === true })}
        aria-label={`Seen: ${FIELD_LABELS[item.field]} at ${item.organisation}`}
      />
      <div className={item.checked ? "flex flex-col gap-1 text-muted-foreground" : "flex flex-col gap-1"}>
        {/* The person's own words and the documents' words, rendered as text. */}
        <label htmlFor={id} className="font-medium">
          {FIELD_LABELS[item.field]} · {item.title} at {item.organisation}
        </label>
        <ul className="text-xs">
          {item.values.map((value) => (
            <li key={value.source}>
              <span className="text-muted-foreground">{value.source}:</span> {value.value}
            </li>
          ))}
        </ul>
        {mark.isError && (
          <p role="alert" className="text-xs text-destructive">
            {mark.error.message}
          </p>
        )}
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
    <Card>
      <CardHeader>
        <CardTitle>Do your sources agree?</CardTitle>
        <p className="text-sm text-muted-foreground">
          Compared: {audit.data.sources.join("; ")}. A recruiter who reads your CV and then your
          profile notices a date or a title that differs. Fix it where it is wrong, or tick it off
          once you have looked.
        </p>
      </CardHeader>
      <CardContent className="text-sm">
        {items.length === 0 ? (
          <p className="text-muted-foreground">They agree on every role&apos;s title and dates.</p>
        ) : (
          <>
            <p className="mb-3 text-muted-foreground">
              {open === 0 ? "Every difference is ticked off." : `${open} of ${items.length} to look at.`}
            </p>
            <ul className="flex flex-col gap-3">
              {items.map((item) => (
                <AuditRow key={item.key} item={item} />
              ))}
            </ul>
          </>
        )}
      </CardContent>
    </Card>
  );
}
