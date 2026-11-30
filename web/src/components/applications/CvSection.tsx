import { useState } from "react";
import { Link, useNavigate } from "react-router";

import type { ApplicationDetail } from "@/api/applications";
import { type CvLanguage, useAnalysis, useCvBuilds, useStartCvBuild } from "@/api/help";
import { useCanWrite } from "@/auth/user";
import { Button } from "@/components/ui/button";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { formatDay } from "@/lib/dates";
import { BUILD_STATUS, LANGUAGE_LABELS } from "@/lib/cv";

/** The application's tailored CVs, and starting a new one from the posting's analysis. */
export function CvSection({ application }: { application: ApplicationDetail }) {
  const builds = useCvBuilds(application.id);
  const analysis = useAnalysis(application.id);
  const start = useStartCvBuild(application.id);
  const canWrite = useCanWrite();
  const navigate = useNavigate();
  const [language, setLanguage] = useState<string>("");
  const analysed = Boolean(analysis.data && analysis.data.requirements.length > 0);

  return (
    <div className="flex flex-col gap-3 text-sm">
      <p className="text-muted-foreground">
        Built from your bank for this posting. The model proposes a rewrite of each bullet; code
        keeps only the ones that claim nothing your bullets do not say, and you decide each line.
      </p>
      {builds.isError && (
        <p role="alert" className="text-destructive">
          {builds.error.message}
        </p>
      )}
      {builds.data && builds.data.length > 0 && (
        <ul className="flex flex-col gap-1">
          {builds.data.map((build) => (
            <li key={build.id} className="flex flex-wrap items-center gap-2">
              <Link to={`/applications/${application.id}/cv/${build.id}`} className="underline">
                CV of {formatDay(build.created_at.slice(0, 10))}
              </Link>
              <span className="text-muted-foreground">
                {LANGUAGE_LABELS[build.language] ?? build.language} · {BUILD_STATUS[build.status]}
                {build.status === "review" && build.undecided > 0 && ` · ${build.undecided} to decide`}
              </span>
            </li>
          ))}
        </ul>
      )}
      {canWrite && !analysed && (
        <p className="text-muted-foreground">Read the posting against your bank first.</p>
      )}
      {canWrite && analysed && (
        <div className="flex flex-wrap items-center gap-2">
          <NativeSelect
            aria-label="Language of the CV"
            value={language}
            onChange={(event) => setLanguage(event.target.value)}
          >
            <NativeSelectOption value="">The posting&apos;s language</NativeSelectOption>
            <NativeSelectOption value="en-CA">English (Canada)</NativeSelectOption>
            <NativeSelectOption value="fr-CA">French (Canada)</NativeSelectOption>
          </NativeSelect>
          <Button
            size="sm"
            disabled={start.isPending}
            onClick={() =>
              start.mutate((language || null) as CvLanguage | null, {
                onSuccess: (build) => void navigate(`/applications/${application.id}/cv/${build.id}`),
              })
            }
          >
            Start a tailored CV
          </Button>
        </div>
      )}
      {start.isError && (
        <p role="alert" className="text-destructive">
          {start.error.message}
        </p>
      )}
    </div>
  );
}
