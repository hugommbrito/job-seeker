import { Link, useNavigate } from "react-router";

import type { ApplicationDetail } from "@/api/applications";
import { useAnalysis, useCoverLetters, useStartCoverLetter } from "@/api/help";
import { useCanWrite } from "@/auth/user";
import { Button } from "@/components/ui/button";
import { formatDay } from "@/lib/dates";
import { BUILD_STATUS, LANGUAGE_LABELS } from "@/lib/cv";

/** The application's cover letters, and drafting one in the posting's language. */
export function LetterSection({ application }: { application: ApplicationDetail }) {
  const letters = useCoverLetters(application.id);
  const analysis = useAnalysis(application.id);
  const start = useStartCoverLetter(application.id);
  const canWrite = useCanWrite();
  const navigate = useNavigate();
  const analysed = Boolean(analysis.data && analysis.data.requirements.length > 0);

  return (
    <div className="flex flex-col gap-3 text-sm">
      <p className="text-muted-foreground">
        A draft from your bullets and your own answers. Every sentence that says more than they do
        is flagged, before and after you edit it.
      </p>
      {letters.data && letters.data.length > 0 && (
        <ul className="flex flex-col gap-1">
          {letters.data.map((letter) => (
            <li key={letter.id} className="flex flex-wrap items-center gap-2">
              <Link to={`/applications/${application.id}/letters/${letter.id}`} className="underline">
                Letter of {formatDay(letter.created_at.slice(0, 10))}
              </Link>
              <span className="text-muted-foreground">
                {LANGUAGE_LABELS[letter.language] ?? letter.language} · {BUILD_STATUS[letter.status]}
                {letter.flagged > 0 && ` · ${letter.flagged} sentence(s) flagged`}
              </span>
            </li>
          ))}
        </ul>
      )}
      {canWrite && analysed && (
        <div>
          <Button
            size="sm"
            variant="outline"
            disabled={start.isPending}
            onClick={() =>
              start.mutate(null, {
                onSuccess: (letter) => void navigate(`/applications/${application.id}/letters/${letter.id}`),
              })
            }
          >
            Draft a cover letter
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
