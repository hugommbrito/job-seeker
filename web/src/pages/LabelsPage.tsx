import { CheckIcon, ListChecksIcon } from "lucide-react";
import { type FormEvent, useState } from "react";

import {
  type LabelVerdict,
  type SampleItem,
  useGiveLabel,
  useLabelSample,
  useRemoveLabel,
} from "@/api/labels";
import { useCanWrite } from "@/auth/user";
import { Tag } from "@/components/common/Tag";
import { Page, PageHeader } from "@/components/layout/Page";
import { EmptyState, ErrorAlert, FormError, Loading } from "@/components/layout/States";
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
    <li className="flex flex-col gap-4 rounded-xl border bg-card p-4 text-sm shadow-xs sm:p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-1">
          <h2 className="text-[0.9375rem] leading-snug font-medium break-words">
            {address ? (
              <a
                className="rounded-sm underline-offset-4 outline-none hover:text-primary hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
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
          <span className="break-words text-muted-foreground">{whereText(item.posting)}</span>
        </div>
        {item.label && (
          <Tag tone="success" className="shrink-0">
            <CheckIcon aria-hidden="true" />
            Labelled
          </Tag>
        )}
      </div>
      {/* Text from outside: shown as text, with its line breaks. */}
      <p className="max-h-72 overflow-y-auto rounded-lg border bg-muted/40 p-3 leading-relaxed break-words whitespace-pre-wrap text-muted-foreground dark:bg-muted/25">
        {item.description_text}
      </p>
      <form onSubmit={submit} className="flex flex-col gap-5">
        <fieldset disabled={!canWrite} className="flex min-w-0 flex-col">
          <legend className="pb-2.5 font-medium">How good a fit is it for you?</legend>
          <div className="flex flex-wrap gap-2">
            {FIT_LABELS.map((label, index) => (
              <label
                key={label}
                className="flex cursor-pointer items-center gap-2 rounded-lg border bg-background px-3 py-1.5 transition-colors hover:bg-muted has-checked:border-primary/40 has-checked:bg-accent has-checked:text-accent-foreground has-disabled:cursor-default has-disabled:opacity-60 has-disabled:hover:bg-background dark:bg-input/30 dark:has-checked:bg-accent"
              >
                <input
                  type="radio"
                  className="accent-primary"
                  name={name}
                  checked={fit === index + 1}
                  onChange={() => setFit(index + 1)}
                />
                <span>
                  <span className="font-medium tabular-nums">{index + 1}</span> · {label}
                </span>
              </label>
            ))}
          </div>
        </fieldset>
        {item.must_haves.length > 0 && (
          <fieldset disabled={!canWrite} className="flex min-w-0 flex-col gap-3">
            <legend className="pb-2.5 font-medium">Do you meet what it requires?</legend>
            {item.must_haves.map((requirement) => (
              <div
                key={requirement.id}
                className="grid items-center gap-1.5 sm:grid-cols-[minmax(0,1fr)_10rem] sm:gap-4"
              >
                <Label
                  htmlFor={`must-${item.id}-${requirement.id}`}
                  className="leading-snug font-normal break-words"
                >
                  {requirement.quote}
                </Label>
                <NativeSelect
                  id={`must-${item.id}-${requirement.id}`}
                  className="w-full"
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
            {error && <FormError>{error.message}</FormError>}
            <div className="flex flex-wrap items-center gap-2">
              <Button
                type="submit"
                aria-label={`Save the label for ${item.posting.title}`}
                disabled={fit === null || give.isPending}
              >
                {item.label ? "Save the change" : "Save"}
              </Button>
              {item.label && (
                <Button
                  type="button"
                  variant="destructive"
                  className="ml-auto"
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
    <Page width="narrow">
      <PageHeader
        title="Label a sample"
        back={{ to: "/feed", label: "Back to the feed" }}
        description="Say what you think of each posting. Your answers are what the ranking is measured against, so the page does not show what the ranking made of any of them. The sample mixes postings that were ranked, postings still waiting and postings your filters ruled out."
        meta={
          sample.data && (
            <p role="status" className="text-sm font-medium tabular-nums">
              {labelled} labelled.{" "}
              <span className="font-normal text-muted-foreground">
                {Object.entries(sample.data.labelled)
                  .map(
                    ([place, count]) =>
                      `${PLACE_LABELS[place] ?? place} ${count} of ${sample.data.per_stratum}`,
                  )
                  .join(" · ")}
              </span>
            </p>
          )
        }
      />
      {sample.isPending && <Loading />}
      {sample.isError && <ErrorAlert>{sample.error.message}</ErrorAlert>}
      {sample.isSuccess && sample.data.items.length === 0 && (
        <EmptyState icon={ListChecksIcon} title="There is nothing to label yet.">
          Postings appear here once some have been ranked.
        </EmptyState>
      )}
      <ul className="flex flex-col gap-4 empty:hidden">
        {sample.data?.items.map((item) => (
          // Keyed by the label's last change too, so that a saved answer is what the form shows.
          <Item key={`${item.id}-${item.label?.updated_at ?? "new"}`} item={item} />
        ))}
      </ul>
    </Page>
  );
}
