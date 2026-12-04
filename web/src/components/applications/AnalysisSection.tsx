import { CircleAlertIcon } from "lucide-react";
import { useState } from "react";

import type { ApplicationDetail } from "@/api/applications";
import { type AnalysedRequirement, type Analysis, useAnalysis, useRequestAnalysis } from "@/api/help";
import { useTracks } from "@/api/profile";
import { useCanWrite } from "@/auth/user";
import { Tag } from "@/components/common/Tag";
import { ErrorAlert, FormError, Loading } from "@/components/layout/States";
import { Button } from "@/components/ui/button";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { EVIDENCE_LABELS } from "@/lib/experience";
import type { Tone } from "@/lib/tones";

const VERDICT_LABELS: Record<string, string> = {
  met: "Met",
  partial: "Partly met",
  missing: "Missing",
  unknown: "Can't tell",
};

/** How each verdict reads at a glance; its word says the same. */
const VERDICT_TONES: Record<string, Tone> = {
  met: "success",
  partial: "warning",
  missing: "danger",
  unknown: "neutral",
};

const REASONS: Record<string, string> = {
  unavailable: "The model is not set up on this instance yet.",
  over_budget: "Today's model calls are used up. Try again tomorrow.",
  paused: "The owner has paused this model task. Try again once it is resumed.",
  denied: "The guest account cannot ask the model.",
  refused: "The model declined to judge this posting.",
  invalid: "The model's answer could not be used.",
  truncated: "The model's answer was cut off.",
  error: "The model could not be reached. Try again later.",
  no_text: "This application keeps no text of the posting, so there is nothing to read.",
  no_tracks: "Add a track first: requirements are judged against its evidence.",
  no_requirements:
    "The saved text asks for nothing to judge. Open the posting as it was saved: it may be a closed posting's page or only the frame of a careers page.",
  quotes_not_found:
    "The model's quotes of the requirements were not in the saved text, so none could be kept. Try again.",
};

function percent(value: number | null): string {
  return value === null ? "nothing to judge" : `${Math.round(value * 100)}%`;
}

function Requirement({ requirement }: { requirement: AnalysedRequirement }) {
  return (
    <li className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0">
      <div className="flex items-start gap-2.5">
        <Tag tone={VERDICT_TONES[requirement.verdict] ?? "neutral"} className="mt-0.5 shrink-0">
          {VERDICT_LABELS[requirement.verdict] ?? requirement.verdict}
        </Tag>
        <p className="min-w-0 leading-relaxed break-words">
          {/* The posting's own words: untrusted, rendered as text. */}
          {requirement.quote}
          {requirement.hands_on && <span className="text-xs text-muted-foreground"> · hands-on</span>}
        </p>
      </div>
      {requirement.flags.includes("evidence_level") && (
        <p className="text-xs text-warning">
          It asks for doing the work yourself; your evidence for it is of leading or overseeing.
        </p>
      )}
      {requirement.bullets.length > 0 && (
        <ul className="ml-1 flex flex-col gap-1 border-l-2 pl-3 text-xs text-muted-foreground">
          {requirement.bullets.map((bullet) => (
            <li key={bullet.id}>
              {EVIDENCE_LABELS[bullet.evidence_level as keyof typeof EVIDENCE_LABELS] ?? bullet.evidence_level}: {bullet.text}
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

function Result({ analysis }: { analysis: Analysis }) {
  const must = analysis.requirements.filter((requirement) => requirement.importance === "must");
  const nice = analysis.requirements.filter((requirement) => requirement.importance === "nice");
  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-col gap-2 rounded-lg bg-muted/60 px-3.5 py-3 dark:bg-muted/40">
        <p className="leading-relaxed">
          Must-haves covered:{" "}
          <strong className="font-semibold tabular-nums">{percent(analysis.coverage_must)}</strong> ·
          Nice-to-haves:{" "}
          <strong className="font-semibold tabular-nums">{percent(analysis.coverage_nice)}</strong>
          <span className="text-muted-foreground">
            {" "}
            · judged against {analysis.track_name || "a removed track"}
            {analysis.requirements_from === "catalog" && ", from the feed's reading"}
          </span>
        </p>
        {analysis.gaps.length > 0 && (
          <p className="flex items-center gap-1.5 font-medium text-destructive">
            <CircleAlertIcon className="size-4 shrink-0" aria-hidden="true" />
            {analysis.gaps.length} must-have(s) your bank shows nothing for.
          </p>
        )}
      </div>
      {(analysis.keywords_matched.length > 0 || analysis.keywords_missing.length > 0) && (
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-xs">
          {analysis.keywords_matched.length > 0 && (
            <div className="contents">
              <dt className="text-muted-foreground">In your bank:</dt>
              <dd className="min-w-0 break-words">{analysis.keywords_matched.join(", ")}</dd>
            </div>
          )}
          {analysis.keywords_missing.length > 0 && (
            <div className="contents">
              <dt className="text-muted-foreground">Not in your bank:</dt>
              <dd className="min-w-0 break-words">{analysis.keywords_missing.join(", ")}</dd>
            </div>
          )}
        </dl>
      )}
      {[
        ["Must-haves", must],
        ["Nice-to-haves", nice],
      ].map(([title, list]) =>
        (list as AnalysedRequirement[]).length > 0 ? (
          <section key={title as string} className="flex flex-col gap-3">
            <h3 className="font-heading text-sm font-semibold">{title as string}</h3>
            <ul className="flex flex-col divide-y">
              {(list as AnalysedRequirement[]).map((requirement) => (
                <Requirement key={requirement.id} requirement={requirement} />
              ))}
            </ul>
          </section>
        ) : null,
      )}
    </div>
  );
}

/** The posting read against the bank: coverage, gaps, keywords. Asking for it uses the model. */
export function AnalysisSection({ application }: { application: ApplicationDetail }) {
  const analysis = useAnalysis(application.id);
  const request = useRequestAnalysis(application.id);
  const tracks = useTracks();
  const canWrite = useCanWrite();
  const [trackId, setTrackId] = useState<string>("");

  if (analysis.isPending) return <Loading />;
  if (analysis.isError) return <ErrorAlert>{analysis.error.message}</ErrorAlert>;
  const data = analysis.data;
  const active = (tracks.data ?? []).filter((track) => track.active);

  const ask = canWrite && data?.status !== "pending" && (
    <div className="flex flex-wrap items-center gap-2">
      {active.length > 1 && (
        <NativeSelect
          aria-label="Track to judge against"
          className="max-w-full"
          value={trackId}
          onChange={(event) => setTrackId(event.target.value)}
        >
          <NativeSelectOption value="">The feed's track, or the first</NativeSelectOption>
          {active.map((track) => (
            <NativeSelectOption key={track.id} value={String(track.id)}>
              {track.name}
            </NativeSelectOption>
          ))}
        </NativeSelect>
      )}
      <Button
        size="sm"
        variant={data ? "outline" : "default"}
        disabled={request.isPending}
        onClick={() => request.mutate(trackId ? Number(trackId) : null)}
      >
        {data ? "Read it again" : "Read the posting against my bank"}
      </Button>
    </div>
  );

  return (
    <div className="flex flex-col gap-4 text-sm">
      {data === null && (
        <p className="leading-relaxed text-muted-foreground">
          Which of the posting&apos;s requirements your bank meets, which it does not, and the
          tools it names that your bank does not. Uses up to two model calls.
        </p>
      )}
      {data?.status === "pending" && <Loading>Reading the posting…</Loading>}
      {data?.status === "not_evaluated" && (
        <p role="status" className="rounded-lg border bg-muted/40 px-3 py-2.5 leading-relaxed dark:bg-muted/20">
          {REASONS[data.error] ?? "The posting could not be read."}
        </p>
      )}
      {data && data.requirements.length > 0 && <Result analysis={data} />}
      {request.isError && <FormError>{request.error.message}</FormError>}
      {ask}
    </div>
  );
}
