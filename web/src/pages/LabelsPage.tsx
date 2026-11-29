import { type FormEvent, useState } from "react";
import { Link } from "react-router";

import {
  type LabelVerdict,
  type SampleItem,
  useGiveLabel,
  useLabelSample,
  useRemoveLabel,
} from "@/api/labels";
import { useCanWrite } from "@/auth/user";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { webAddress, whereText } from "@/lib/feed";
import { FIT_LABELS, PLACE_LABELS } from "@/lib/labels";

/**
 * One posting to label. Nothing here says what the ranking made of it, on purpose: a label
 * given while looking at the ranking's answer would only repeat it.
 */
function Item({ item }: { item: SampleItem }) {
  const canWrite = useCanWrite();
  const give = useGiveLabel();
  const remove = useRemoveLabel();
  const [fit, setFit] = useState<number | null>(item.label?.fit ?? null);
  const [verdicts, setVerdicts] = useState<Record<string, LabelVerdict | "">>(() =>
    Object.fromEntries(
      (item.label?.requirements ?? []).map((entry) => [entry.requirement_id, entry.verdict]),
    ),
  );
  const [note, setNote] = useState(item.label?.note ?? "");
  const address = webAddress(item.posting.url);
  const name = `fit-${item.id}`;
  const error = give.error ?? remove.error;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (fit === null) return;
    give.mutate({
      id: item.id,
      label: {
        fit,
        note,
        requirements: item.must_haves.flatMap((requirement) => {
          const verdict = verdicts[requirement.id];
          return verdict ? [{ requirement_id: requirement.id, verdict }] : [];
        }),
      },
    });
  }

  return (
    <li className="flex flex-col gap-3 rounded-lg border p-3 text-sm">
      <div className="flex items-start justify-between gap-2">
        <div className="flex min-w-0 flex-col gap-0.5">
          <h2 className="font-medium">
            {address ? (
              <a
                className="underline-offset-2 hover:underline"
                href={address}
                target="_blank"
                rel="noopener noreferrer"
              >
                {item.posting.title}
              </a>
            ) : (
              item.posting.title
            )}
          </h2>
          <span className="text-muted-foreground">{whereText(item.posting)}</span>
        </div>
        {item.label && <Badge variant="secondary">Labelled</Badge>}
      </div>
      {/* Text from outside: shown as text, with its line breaks. */}
      <p className="max-h-72 overflow-y-auto whitespace-pre-wrap rounded-md bg-muted/40 p-2 text-muted-foreground">
        {item.description_text}
      </p>
      <form onSubmit={submit} className="flex flex-col gap-3">
        <fieldset disabled={!canWrite} className="flex flex-col gap-1.5">
          <legend className="pb-1 font-medium">How good a fit is it for you?</legend>
          <div className="flex flex-wrap gap-x-4 gap-y-1">
            {FIT_LABELS.map((label, index) => (
              <label key={label} className="flex items-center gap-1.5">
                <input
                  type="radio"
                  name={name}
                  checked={fit === index + 1}
                  onChange={() => setFit(index + 1)}
                />
                {index + 1} · {label}
              </label>
            ))}
          </div>
        </fieldset>
        {item.must_haves.length > 0 && (
          <fieldset disabled={!canWrite} className="flex flex-col gap-2">
            <legend className="pb-1 font-medium">Do you meet what it requires?</legend>
            {item.must_haves.map((requirement) => (
              <div key={requirement.id} className="grid items-center gap-1 sm:grid-cols-[1fr_10rem]">
                <Label htmlFor={`must-${item.id}-${requirement.id}`} className="font-normal">
                  {requirement.quote}
                </Label>
                <NativeSelect
                  id={`must-${item.id}-${requirement.id}`}
                  value={verdicts[requirement.id] ?? ""}
                  onChange={(event) =>
                    setVerdicts({
                      ...verdicts,
                      [requirement.id]: event.target.value as LabelVerdict | "",
                    })
                  }
                >
                  <NativeSelectOption value="">No answer</NativeSelectOption>
                  <NativeSelectOption value="met">Yes</NativeSelectOption>
                  <NativeSelectOption value="partial">Partly</NativeSelectOption>
                  <NativeSelectOption value="missing">No</NativeSelectOption>
                </NativeSelect>
              </div>
            ))}
          </fieldset>
        )}
        {canWrite && (
          <>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor={`note-${item.id}`}>A note to yourself</Label>
              <Input
                id={`note-${item.id}`}
                maxLength={500}
                value={note}
                onChange={(event) => setNote(event.target.value)}
              />
            </div>
            {error && (
              <p role="alert" className="text-destructive">
                {error.message}
              </p>
            )}
            <div className="flex gap-2">
              <Button
                type="submit"
                size="sm"
                aria-label={`Save the label for ${item.posting.title}`}
                disabled={fit === null || give.isPending}
              >
                {item.label ? "Save the change" : "Save"}
              </Button>
              {item.label && (
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  aria-label={`Remove the label for ${item.posting.title}`}
                  disabled={remove.isPending}
                  onClick={() => remove.mutate(item.id)}
                >
                  Remove the label
                </Button>
              )}
            </div>
          </>
        )}
      </form>
    </li>
  );
}

export function LabelsPage() {
  const sample = useLabelSample();
  const labelled = sample.data ? Object.values(sample.data.labelled).reduce((a, b) => a + b, 0) : 0;

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4 p-4">
      <h1 className="font-heading text-lg font-semibold">Label a sample</h1>
      <p className="text-sm text-muted-foreground">
        Say what you think of each posting. Your answers are what the ranking is measured
        against, so the page does not show what the ranking made of any of them. The sample
        mixes postings that were ranked, postings still waiting and postings your filters ruled
        out. <Link className="underline" to="/feed">Back to the feed</Link>
      </p>
      {sample.isError && (
        <p role="alert" className="text-sm text-destructive">
          {sample.error.message}
        </p>
      )}
      {sample.data && (
        <p role="status" className="text-sm">
          {labelled} labelled.{" "}
          <span className="text-muted-foreground">
            {Object.entries(sample.data.labelled)
              .map(
                ([place, count]) =>
                  `${PLACE_LABELS[place] ?? place} ${count} of ${sample.data.per_stratum}`,
              )
              .join(" · ")}
          </span>
        </p>
      )}
      {sample.isSuccess && sample.data.items.length === 0 && (
        <p className="text-sm text-muted-foreground">
          There is nothing to label yet. Postings appear here once some have been ranked.
        </p>
      )}
      <ul className="flex flex-col gap-3">
        {sample.data?.items.map((item) => (
          // Keyed by the label's last change too, so that a saved answer is what the form shows.
          <Item key={`${item.id}-${item.label?.updated_at ?? "new"}`} item={item} />
        ))}
      </ul>
    </div>
  );
}
